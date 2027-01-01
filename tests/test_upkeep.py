"""Briefings and the weekly memory tidy."""
import pytest
from datetime import timedelta

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN

OPTIONS = {
    "persona": "Nova",
    "speakers": ["assist_satellite.kitchen"],
    "default_speaker": "assist_satellite.kitchen",
    "quiet_start": "00:00:00",
    "quiet_end": "00:00:00",
    "notice_entities": ["binary_sensor.bedroom_window", "binary_sensor.back_door"],
}


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data=OPTIONS, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    hass.states.async_set("binary_sensor.bedroom_window", "on", {"device_class": "window", "friendly_name": "Bedroom window"})
    hass.states.async_set("binary_sensor.back_door", "off", {"device_class": "door", "friendly_name": "Back door"})
    hass.states.async_set("weather.home", "rainy", {"temperature": 9, "temperature_unit": "°C"})
    return entry


def _ai(hass: HomeAssistant, reply):
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": reply}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


async def test_briefing_facts_and_tool(hass: HomeAssistant, freezer) -> None:
    # midday, so a reminder in 30 minutes is still today (on the real clock this failed half an hour before midnight)
    freezer.move_to("2026-06-15 12:00:00+00:00")
    await _setup(hass)
    await hass.services.async_call(DOMAIN, "remind", {"message": "Put the bins out.", "minutes": 30}, blocking=True)
    facts = await hass.services.async_call(DOMAIN, "briefing", {"speak": False}, blocking=True, return_response=True)
    assert facts["weather"] == "rainy, 9°C"
    assert facts["open_now"] == ["Bedroom window"]
    assert facts["reminders_today"][0].startswith("Put the bins out. at ")
    # The voice tool must honour actual Assist exposure, unlike the admin service.
    from homeassistant.setup import async_setup_component
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    assert await async_setup_component(hass, "homeassistant", {})
    async_expose_entity(hass, "conversation", "binary_sensor.bedroom_window", True)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_briefing", tool_args={}))
    assert out["open_now"] == ["Bedroom window"]
    async_expose_entity(hass, "conversation", "binary_sensor.bedroom_window", False)
    assert "open_now" not in await api.async_call_tool(llm.ToolInput(tool_name="sentient_briefing", tool_args={}))


async def test_spoken_briefing(hass: HomeAssistant) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, "It's raining and the bedroom window is open. Nothing else to report.")
    res = await hass.services.async_call(DOMAIN, "briefing", {}, blocking=True, return_response=True)
    assert res["spoken"] and said[-1].data["message"].startswith("It's raining")
    assert "Bedroom window" in ai[0].data["instructions"]


async def test_tidy_places_unproved_merges_in_review_without_rewriting_or_removing(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    mem = entry.runtime_data.memory
    texts = [
        "The bins go out on Thursday nights.", "Bins: Thursday evening, put them out.",
        "There are two cats.", "The cats are called Milo and Luna.", "object in the shed has all its portions",
        "The kitchen light is best at 60 percent in the evening.", "Alex has a Yamaha FZ6.",
        "The rabbits live in the hutch by the shed.", "Dinner is usually at six.",
    ]
    ids = [mem.add(t).id for t in texts]
    _ai(hass, {
        "remove": f"{ids[4]}, nonsense-id",
        "merge": f"{ids[2]},{ids[3]} => There are two cats, Milo and Luna.\n{ids[0]},{ids[1]} => The bins go out on Thursday nights.",
    })
    res = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert res["result"] == "merged 0, removed 0, 1 pair to check"
    assert {m.text for m in mem.items} == set(texts)
    # Same bin subject and day are corroborating evidence to review; the
    # count and names of cats are complementary facts, not duplicates.
    assert set(mem.suggested) == {"|".join(sorted((ids[0],ids[1])))}


async def test_tidy_never_removes_any_unique_record_from_model_proposals(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    mem = entry.runtime_data.memory
    ids = [mem.add(f"Fact number {n} about {w}").id for n, w in enumerate(
        ["apples", "boats", "clocks", "doors", "eggs", "fields", "gates", "hills", "inks"])]
    _ai(hass, {"remove": ",".join(ids)})
    res = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert res["result"] == "merged 0, removed 0"
    assert len(mem.items) == 9


async def test_briefing_sections_todo_system_and_off(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    hass.states.async_set("todo.shopping", "2", {"friendly_name": "Shopping"})
    hass.states.async_set("sensor.cpu_temp", "61", {"friendly_name": "CPU temperature", "unit_of_measurement": "°C"})
    hass.states.async_set("update.frigate", "on", {"friendly_name": "Frigate update"})

    async def get_items(call: ServiceCall):
        return {"todo.shopping": {"items": [{"summary": "Milk", "status": "needs_action"}, {"summary": "Bread"}]}}

    hass.services.async_register("todo", "get_items", get_items, supports_response=SupportsResponse.ONLY)
    hass.config_entries.async_update_entry(entry, options={
        **OPTIONS, "briefing_sections": ["weather", "todo", "system"],
        "briefing_todo": ["todo.shopping"], "briefing_system": ["sensor.cpu_temp"],
    })
    await hass.async_block_till_done()
    facts = await hass.services.async_call(DOMAIN, "briefing", {"speak": False}, blocking=True, return_response=True)
    assert set(facts) == {"weather", "to_do", "system"}
    assert facts["to_do"] == {"Shopping": ["Milk", "Bread"]}
    assert facts["system"] == {"updates_available": ["Frigate update"], "CPU temperature": "61 °C"}

    hass.config_entries.async_update_entry(entry, options={**OPTIONS, "briefings": False})
    await hass.async_block_till_done()
    facts = await hass.services.async_call(DOMAIN, "briefing", {"speak": False}, blocking=True, return_response=True)
    assert facts == {"briefings": "turned off in Sentient's settings"}


async def test_briefing_page_keeps_other_settings(hass: HomeAssistant) -> None:
    from homeassistant.data_entry_flow import FlowResultType

    entry = await _setup(hass)
    hass.config_entries.async_update_entry(entry, options={"chattiness": "chatty", "quiet_start": "21:00:00"})
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "briefing"})
    assert result["step_id"] == "briefing"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"briefings": True, "briefing_sections": ["time", "todo"], "briefing_time": "07:30:00"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["chattiness"] == "chatty" and entry.options["quiet_start"] == "21:00:00"
    assert entry.options["briefing_sections"] == ["time", "todo"] and entry.options["briefing_time"] == "07:30:00"


async def test_morning_briefing_when_someone_gets_up_even_in_quiet_hours(hass: HomeAssistant, freezer) -> None:
    """Up and about (movement in two rooms) gives the briefing in that one room straight away, once a day."""
    from unittest.mock import patch

    from homeassistant.util import dt as dt_util

    from custom_components.sentient.sleep import EVENT_SLEEP

    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=7, minute=10)))
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        **OPTIONS, "quiet_start": "21:00:00", "quiet_end": "09:30:00", "morning_briefing": True,
        "morning_briefing_quiet": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")
    _ai(hass, "Morning. It's raining.")
    speech = entry.runtime_data.speech
    with patch.object(type(speech), "pick_speaker", lambda self, important=True: ["assist_satellite.kitchen"]):
        speech.nobody_about = False
        hass.bus.async_fire(EVENT_SLEEP, {"asleep": True})
        hass.bus.async_fire(EVENT_SLEEP, {"asleep": False, "why": "moving about in two rooms"})
        await hass.async_block_till_done()
        assert said and said[-1].data["message"] == "Morning. It's raining."
        hass.bus.async_fire(EVENT_SLEEP, {"asleep": False})
        await hass.async_block_till_done()
    assert len(said) == 1  # once a day


async def test_morning_briefing_waits_for_a_chosen_room(hass: HomeAssistant, freezer) -> None:
    """With morning rooms chosen, getting up upstairs says nothing; walking into the living room gives it there."""
    from homeassistant.helpers import area_registry as ar, entity_registry as er
    from homeassistant.util import dt as dt_util

    from custom_components.sentient.sleep import EVENT_SLEEP

    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=7, minute=10)))
    lounge = ar.async_get(hass).async_create("Living room")
    reg = er.async_get(hass)
    reg.async_get_or_create("assist_satellite", "test", "lounge_sat", suggested_object_id="lounge")
    reg.async_update_entity("assist_satellite.lounge", area_id=lounge.id)
    reg.async_get_or_create("binary_sensor", "test", "lounge_motion", suggested_object_id="lounge_motion")
    reg.async_update_entity("binary_sensor.lounge_motion", area_id=lounge.id)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        **OPTIONS, "speakers": ["assist_satellite.kitchen", "assist_satellite.lounge"], "quiet_start": "21:00:00",
        "quiet_end": "09:30:00", "morning_briefing": True, "morning_briefing_areas": [lounge.id],
        "morning_briefing_quiet": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for s in ("assist_satellite.kitchen", "assist_satellite.lounge"):
        hass.states.async_set(s, "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")
    _ai(hass, "Morning. It's raining.")
    hass.bus.async_fire(EVENT_SLEEP, {"asleep": False})
    await hass.async_block_till_done()
    assert not said  # up, but not in a morning room yet
    hass.states.async_set("binary_sensor.lounge_motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.lounge_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert said and said[-1].data["entity_id"] == ["assist_satellite.lounge"]


async def test_up_early_in_quiet_hours_waits_for_them_to_end(hass: HomeAssistant, freezer) -> None:
    """Live 13 Nov: someone in the kitchen at 06:50 got the briefing, with quiet hours until 08:00. By default
    it now waits, and walking into the room after quiet hours gives it."""
    from homeassistant.helpers import area_registry as ar, entity_registry as er
    from homeassistant.util import dt as dt_util

    from custom_components.sentient.sleep import EVENT_SLEEP

    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=6, minute=50)))
    kitchen = ar.async_get(hass).async_create("Kitchen")
    reg = er.async_get(hass)
    reg.async_get_or_create("assist_satellite", "test", "k_sat", suggested_object_id="kitchen")
    reg.async_update_entity("assist_satellite.kitchen", area_id=kitchen.id)
    reg.async_get_or_create("binary_sensor", "test", "k_motion", suggested_object_id="kitchen_motion")
    reg.async_update_entity("binary_sensor.kitchen_motion", area_id=kitchen.id)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        **OPTIONS, "quiet_start": "20:30:00", "quiet_end": "08:00:00", "morning_briefing": True,
        "morning_briefing_areas": [kitchen.id]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")
    _ai(hass, "Morning. It's raining.")
    hass.bus.async_fire(EVENT_SLEEP, {"asleep": False, "why": "moving about in two rooms"})
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert not said  # 06:50: quiet hours
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=8, minute=5)))
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert said and said[-1].data["message"] == "Morning. It's raining."


async def test_a_restart_mid_morning_doesnt_give_the_briefing_again(hass: HomeAssistant, freezer, hass_storage) -> None:
    """Live 13 Nov: the kitchen briefing at 09:25, then again at 10:49 after Sentient restarted. The day it was
    given is saved, and a motion sensor coming back after the restart doesn't count as someone walking in."""
    from homeassistant.helpers import area_registry as ar, entity_registry as er
    from homeassistant.util import dt as dt_util

    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=9, minute=25)))
    kitchen = ar.async_get(hass).async_create("Kitchen")
    reg = er.async_get(hass)
    reg.async_get_or_create("assist_satellite", "test", "k_sat", suggested_object_id="kitchen")
    reg.async_update_entity("assist_satellite.kitchen", area_id=kitchen.id)
    reg.async_get_or_create("binary_sensor", "test", "k_motion", suggested_object_id="kitchen_motion")
    reg.async_update_entity("binary_sensor.kitchen_motion", area_id=kitchen.id)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        **OPTIONS, "quiet_start": "21:00:00", "quiet_end": "08:00:00", "morning_briefing": True,
        "morning_briefing_areas": [kitchen.id]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")
    _ai(hass, "Morning. It's raining.")
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert not said  # nothing to something: a sensor coming back, not someone walking in
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert len(said) == 1
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass_storage["sentient.morning_briefing"]["data"]["day"] == dt_util.now().date().isoformat()

    assert await hass.config_entries.async_reload(entry.entry_id)  # the restart
    await hass.async_block_till_done()
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=10, minute=49)))
    hass.states.async_set("binary_sensor.kitchen_motion", "unavailable")
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert len(said) == 1  # given once today, restart or not


async def test_tidy_never_drops_pinned_or_unproved_unique_memory(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    mem = entry.runtime_data.memory
    ids = [mem.add(f"Fact number {n} about {w}").id for n, w in enumerate(
        ["apples", "boats", "clocks", "doors", "eggs", "fields", "gates", "hills", "inks"])]
    mem.pin(ids[0])
    _ai(hass, {"remove": f"{ids[0]},{ids[1]}", "merge": ""})
    await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert mem.get(ids[0]) is not None and mem.get(ids[1]) is not None
    assert not entry.runtime_data.timeline.since(1, ["learned"], 10)
    note = entry.runtime_data.timeline.since(1, ["mind"], 10)[0]
    assert note["text"].startswith("Weekly memory tidy: merged 0, removed 0")


async def test_a_briefing_that_mentions_the_animals_takes_what_was_kept_about_them(hass: HomeAssistant) -> None:
    from unittest.mock import AsyncMock, patch

    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.followyou.keep("Overnight, it's down to -1 degrees in the rabbit hutch.", source="animals", hours=4)
    rt.followyou.keep("The parcel has arrived.", source="parcel", hours=4)
    async_mock_service(hass, "assist_satellite", "announce")
    _ai(hass, "Morning. The hutch is at minus one.")
    with patch("custom_components.sentient.upkeep.gather_briefing",
               AsyncMock(return_value={"animals_outside": ["the rabbit hutch is at -1 degrees"]})):
        await rt.upkeep.async_speak_briefing()
    assert [q["source"] for q in rt.followyou.queue] == ["parcel"]


async def test_related_words_let_recall_find_a_memory_by_meaning(hass: HomeAssistant) -> None:
    """'Fancy a cuppa?' shares no words with 'the kettle starts about nine': the nightly related words fix that."""
    entry = await _setup(hass)
    rt = entry.runtime_data
    kettle = rt.memory.add("The kettle starts up around nine every morning.")
    rt.memory.add("The bins go out on Thursday nights.")
    assert rt.memory.search("fancy a cuppa", count_hits=False) == []
    calls = _ai(hass, {"tags": f"{kettle.id}: brew, tea, cuppa, drink, kettle\nnonsense line\nabc123: ignored"})
    result = await rt.upkeep.async_tag_memories()
    assert result["tagged"] == 1 and len(calls) == 1
    assert kettle.tags == ["brew", "tea", "cuppa", "drink"]  # its own word isn't repeated
    assert rt.memory.search("fancy a cuppa", count_hits=False) == []  # switch off: words kept but not used
    rt.memory.use_tags = True
    assert rt.memory.search("fancy a cuppa", count_hits=False) == [kettle]
    assert [m.id for m in rt.memory.untagged()] != [kettle.id]  # only the untagged one is asked about tomorrow
    rt.memory.update(kettle.id, "The kettle starts up around ten every morning.")
    assert kettle.tags == []  # new wording: worked out again


async def test_the_speakers_own_memories_come_first(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    mem = entry.runtime_data.memory
    mine = mem.add("Likes oat milk in tea.", owner="conah")
    for fact in ("The shed key is on the hook.", "The loft ladder sticks.", "Bin day is Thursday.",
                 "The porch light is on a timer.", "The cats are Cookie and Daisy.", "The boiler was serviced in May.",
                 "The router is in the hallway.", "Spare bulbs are under the sink."):
        mem.add(fact)
    assert mine not in mem.for_prompt("", 6)
    assert mem.for_prompt("", 6, owner="Conah")[0] is mine


def test_one_off_events_are_not_memories() -> None:
    from custom_components.sentient.memory import one_off_event

    assert one_off_event("Kayleigh's car left the drive at nine thirty-four this morning.")
    assert one_off_event("Kayleigh's car left the drive at nine thirty-four on 18 November 2026.")
    assert one_off_event("A person was in the garden at 22:30 last night.")
    assert not one_off_event("Conah leaves for work most mornings between about 6:50 and 7:05.")
    assert not one_off_event("The kettle starts up around nine every morning.")
    assert not one_off_event("Kayleigh drives a black Ford Kuga.")


async def test_the_same_memory_twice_becomes_one_overnight(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    mem = entry.runtime_data.memory
    told = mem.add("The vacuum is called Viomi.", source="service")
    again = mem.add("The vacuum is called Viomi", category="person", source="google_ai")  # filed differently
    again.hits = 3
    pinned_a = mem.add("Conah is pronounced Connor.")
    pinned_b = mem.add("Always pronounce Conah's name as Connor.")
    mem.pin(pinned_a.id), mem.pin(pinned_b.id)
    assert mem.get(again.id) is again  # different categories: the store keeps both when they're added
    from dataclasses import replace
    duplicate = replace(told, id="12345678", text="Vacuum is called Viomi", hits=4,
                        used="2026-01-01T12:00:00+00:00")
    mem._items.append(duplicate)
    dropped = mem.merge_duplicates()
    assert dropped == ["Vacuum is called Viomi"]
    assert mem.get(told.id) is told and told.hits == 4 and told.used == duplicate.used
    assert mem.get(again.id) is again and again.hits == 3  # differing category/provenance needs review
    assert mem.get(pinned_a.id) and mem.get(pinned_b.id)
    assert mem.merge_duplicates() == []


async def test_the_tidy_puts_pinned_duplicates_in_the_check_up(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    rt = entry.runtime_data
    mem = rt.memory
    ids = [mem.add(f"Fact number {n} about {w}").id for n, w in enumerate(
        ["apples", "boats", "clocks", "doors", "eggs", "fields", "gates", "hills"])]
    a = mem.add("Conah is pronounced Connor.")
    b = mem.add("My name is spelled CONAH, and it is pronounced Connor")
    mem.pin(a.id)
    _ai(hass, {"remove": "", "merge": f"{a.id},{b.id} => Conah is pronounced Connor."})
    await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert mem.get(a.id).text == "Conah is pronounced Connor." and mem.get(b.id) is not None  # nothing rewritten
    pairs = mem.review()
    assert pairs[0]["pair"] == "|".join(sorted((a.id, b.id))) and pairs[0]["kind"] == "possible"
    assert any(i["text"].startswith("Weekly memory tidy: merged 0, removed 0, 1 pair to check")
               for i in rt.timeline.since(1, ["mind"], 10))
    assert mem.resolve(pairs[0]["pair"], a.id) and mem.get(b.id) is None
    assert all(p["pair"] != pairs[0]["pair"] for p in mem.review())
    del ids


async def test_choosing_between_duplicates_is_not_announced_as_learned(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    mem = entry.runtime_data.memory
    a = mem.add("Conah is pronounced Connor.")
    b = mem.add("My name is spelled CONAH, and it is pronounced Connor")
    assert mem.resolve("|".join(sorted((a.id, b.id))), a.id)
    assert mem.changed[-1]["kind"] == "merged"  # the evening "I've updated what I know" only says replacements


def test_items_told_before_are_taken_out_of_the_briefing() -> None:
    """20 Nov: the door-sensor batteries and the to-do item were read out for the third morning running."""
    from custom_components.sentient.upkeep import briefing_keys, drop_told

    yesterday = {"system": {"problems": ["backdoor sensor Battery is running down about 5× faster than it used to"],
                            "CPU": "45 °C"},
                 "to_do": {"To do": ["Clean the kitchen"]}, "open_now": ["Bedroom window"]}
    today = {"system": {"problems": ["backdoor sensor Battery is running down about 6× faster than it used to",
                                     "Hallway tablet is offline"], "CPU": "44 °C"},
             "to_do": {"To do": ["Clean the kitchen", "Ring the dentist"]}, "open_now": ["Bedroom window"]}
    out = drop_told(today, briefing_keys(yesterday))
    assert out["system"]["problems"] == ["Hallway tablet is offline"]  # the battery's only number changed
    assert out["to_do"] == {"To do": ["Ring the dentist"]}
    assert out["open_now"] == ["Bedroom window"]  # what's open now is always said
    assert drop_told(yesterday, briefing_keys(yesterday)) == {"system": {"CPU": "45 °C"}, "open_now": ["Bedroom window"]}


async def test_short_digest_uses_calibrated_alternative(hass):
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.options.update({"ai_routing_enabled": True, "ai_task_entity": "ai_task.main",
                       "ai_routing_alternative": "ai_task.fast", "ai_routing_primary_cost": 0.01,
                       "ai_routing_alternative_cost": 0, "ai_routing_max_p95_ms": 4000})
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.fast", "idle")
    for entity in ("ai_task.main", "ai_task.fast"):
        for _ in range(20):
            rt.ai._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, True, 100)
    calls = _ai(hass, "A quiet day.")
    from custom_components.sentient.upkeep import Upkeep
    upkeep = Upkeep(hass, lambda: rt)
    result = await upkeep._ai("Sentient: daily digest", "Summarise this fictional test day.", None)
    assert result == "A quiet day."
    assert calls[-1].data["entity_id"] == "ai_task.fast"
    await upkeep._ai("Sentient: tidy memory", "test", {"remove": {"selector": {"text": {}}}})
    assert calls[-1].data["entity_id"] == "ai_task.main"


async def test_real_tidy_service_never_sends_person_owned_memories_or_destroys_unproved_facts(hass):
    entry = await _setup(hass)
    rt = entry.runtime_data
    mem = rt.memory
    rows = [mem.add(f"Unique household fact {n} about {w}") for n, w in enumerate(
        ["apples", "boats", "clocks", "doors", "eggs", "fields", "gates", "hills"])]
    # An eligible shared pair keeps the AI path reachable; the unrelated
    # proposed deletion and private/owned records remain outside authority.
    mem.add("The kitchen kettle is a silver electric model")
    mem.add("The kitchen kettle is an electric model with a fixed lid")
    owned = mem.add("My own secret preference", owner="alex")
    personal = mem.add("A person's everyday note", person="profile-id", level="everyday")
    private = mem.add("A private diary entry", person="profile-id", level="private")
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    legacy = mem.add("Alex: a legacy voice-owned fact")
    ai = _ai(hass, {"remove": f"{rows[0].id},{owned.id},{private.id}", "merge": f"{rows[1].id},{rows[2].id} => A fabricated sentence"})
    before = [m.as_dict() for m in mem.all_items]
    result = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert len(ai) == 1
    for row in (owned, personal, private, legacy):
        assert row.text not in ai[0].data["instructions"]
        assert row.id not in ai[0].data["instructions"]
    assert [m.as_dict() for m in mem.all_items] == before
    assert mem._pair(rows[1], rows[2]) not in mem.suggested
    assert "pair to check" not in result["result"]


async def test_real_tidy_service_exact_duplicates_need_no_ai_and_preserve_metadata(hass):
    from dataclasses import replace
    from custom_components.sentient.memory import Memory

    entry = await _setup(hass)
    rt = entry.runtime_data
    store = rt.memory
    survivor = store.add("The bins are collected on Friday", source="service")
    survivor.hits = 3
    survivor.tags = ["refuse"]
    survivor.links = ["sensor.bins"]
    # Even an explicitly enabled learn-only background trial should not
    # spend either provider on a deterministic operation.
    rt.options["ai_routing_background_trial"] = True
    duplicate = replace(survivor, id="12345678")
    store._items.append(duplicate)
    distinct = replace(survivor, id="87654321", text="The bins are collected on Thursday")
    different_metadata = replace(survivor, id="23456789", tags=["rubbish"])
    store._items.extend([distinct, different_metadata])
    for i in range(6):
        store._items.append(Memory(f"Household record {i}", source="service"))
    ai = _ai(hass, {"remove": duplicate.id})
    before = survivor.as_dict()
    result = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert not ai
    assert store.get(duplicate.id) is None
    assert survivor.as_dict() == before
    assert store.get(distinct.id) is distinct and store.get(different_metadata.id) is different_metadata
    assert "removed 1" in result["result"]


async def test_real_tidy_service_rejects_ownership_change_during_provider(hass):
    entry = await _setup(hass)
    rt = entry.runtime_data
    store = rt.memory
    rows = [store.add(f"Unique household fact {i} about {w}") for i,w in enumerate(
        ["apples", "boats", "clocks", "doors", "eggs", "fields", "gates", "hills"])]
    # The provider must actually be entered before ownership is changed.
    rows.extend([store.add("The kitchen kettle is a silver electric model"),
                 store.add("The kitchen kettle is an electric model with a fixed lid")])
    calls = []
    async def generate(call):
        calls.append(call)
        store.assign(rows[0].id, "profile", "alex", "personal")
        return {"data": {"remove": rows[0].id, "merge": f"{rows[1].id},{rows[2].id} => Unproved rewrite"}}
    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    result = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert calls and "skipped" in result
    assert store.get(rows[0].id) is rows[0]
    assert len(store.items) == len(rows)
    assert not store.suggested


async def test_real_nightly_memory_keeps_owned_duplicates_out_of_household_logs(hass):
    from dataclasses import replace
    from homeassistant.util import dt as dt_util
    entry = await _setup(hass)
    rt = entry.runtime_data
    store = rt.memory
    shared = store.add("The kettle is called Kettle")
    personal = store.add("A person's confidential reminder", owner="alex")
    own_copy = replace(personal, id="23456789")
    shared_copy = replace(shared, id="12345678")
    store._items.extend([own_copy, shared_copy])
    rt.upkeep._nightly_memory(dt_util.utcnow())
    assert store.get(own_copy.id) is own_copy and store.get(personal.id) is personal
    assert store.get(shared.id) is shared and store.get(shared_copy.id) is None
    assert personal.text not in str(rt.timeline.since(1, ["mind"], 10))


async def test_real_nightly_tagging_ranks_only_household_records(hass):
    entry = await _setup(hass)
    rt = entry.runtime_data
    store = rt.memory
    shared = store.add("The rabbit hutch needs cleaning")
    personal = store.add("A person's confidential reminder", owner="alex")
    ai = _ai(hass, {"tags": f"{shared.id}: rabbits"})
    result = await rt.upkeep.async_tag_memories(limit=1)
    assert len(ai) == 1
    assert shared.text in ai[0].data["instructions"] and personal.text not in ai[0].data["instructions"]
    assert result["tagged"] == 1 and shared.tags and not personal.tags


async def test_real_exact_tidy_preserves_dismissed_and_pinned_pairs_with_original_budget(hass):
    from dataclasses import replace
    from custom_components.sentient.memory import Memory
    entry = await _setup(hass)
    store = entry.runtime_data.memory
    first = Memory("An exactly duplicated household record", id="10000001", source="service")
    copies = [replace(first, id=f"1000000{i}") for i in range(2,8)]
    pinned = Memory("A pinned record", id="20000001", pinned=True)
    pinned_copy = replace(pinned,id="20000002")
    store._items.extend([first,*copies,pinned,pinned_copy])
    store.reviewed.append(store._pair(first,copies[0]))
    ai = _ai(hass, {"remove": copies[0].id})
    result = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert not ai and "removed 3" in result["result"]  # 9 records, at most one third
    assert store.get(first.id) is first and store.get(copies[0].id) is copies[0]
    assert store.get(pinned.id) is pinned and store.get(pinned_copy.id) is pinned_copy
    assert len(store.items)==6

async def _personal_briefing_setup(hass, freezer):
    from homeassistant.helpers import area_registry as ar, entity_registry as er
    from homeassistant.util import dt as dt_util

    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=8, minute=10)))
    rooms = ar.async_get(hass)
    kitchen = rooms.async_create("Kitchen")
    lounge = rooms.async_create("Living room")
    reg = er.async_get(hass)
    for eid, area in (("assist_satellite.kitchen", kitchen), ("assist_satellite.lounge", lounge),
                      ("binary_sensor.kitchen_motion", kitchen), ("binary_sensor.lounge_motion", lounge)):
        domain, object_id = eid.split(".")
        row = reg.async_get_or_create(domain, "test", object_id, suggested_object_id=object_id)
        reg.async_update_entity(row.entity_id, area_id=area.id)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        **OPTIONS, "speakers": ["assist_satellite.kitchen", "assist_satellite.lounge"],
        "morning_briefing": True, "morning_briefing_areas": [kitchen.id],
        "room_tracking": True, "room_trackers": ["sensor.person_a_room", "sensor.person_b_room"],
        "morning_briefing_tracker": "sensor.person_a_room", "all_occupied": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    hass.states.async_set("assist_satellite.lounge", "idle")
    for eid in ("binary_sensor.kitchen_motion", "binary_sensor.lounge_motion"):
        hass.states.async_set(eid, "off", {"device_class": "motion"})
    hass.states.async_set("sensor.person_a_room", "Living room", {"area_id": lounge.id})
    hass.states.async_set("sensor.person_b_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done()
    return entry.runtime_data, kitchen, lounge


async def test_personal_morning_briefing_requires_selected_tracker_and_same_room(hass, freezer):
    """An unrelated household member cannot trigger a personal briefing."""
    from custom_components.sentient.sleep import EVENT_SLEEP

    rt, kitchen, lounge = await _personal_briefing_setup(hass, freezer)
    calls = _ai(hass, "Morning. It's raining.")
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    hass.bus.async_fire(EVENT_SLEEP, {"asleep": False})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said and not calls
    hass.states.async_set("sensor.person_a_room", "unavailable", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said and not calls
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said and not calls  # reconnect is not entry
    # Partner motion while our tag is stationary must not trigger it.
    for _ in range(2):
        hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
        hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
        await hass.async_block_till_done(wait_background_tasks=True)
    assert not said and not calls
    hass.states.async_set("sensor.person_a_room", "Living room", {"area_id": lounge.id})
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(said) == 1 and said[0].data["entity_id"] == ["assist_satellite.kitchen"]
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.lounge_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(said) == 1


async def test_personal_morning_briefing_stale_recipient_and_manual_service(hass, freezer):
    from homeassistant.util import dt as dt_util

    rt, kitchen, _lounge = await _personal_briefing_setup(hass, freezer)
    calls = _ai(hass, "Morning. It's raining.")
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    freezer.tick(timedelta(minutes=6))
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    rt.upkeep._maybe_briefing(rt, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said and not calls
    rt.options["morning_briefing"] = False
    await hass.services.async_call(DOMAIN, "briefing", {}, blocking=True, return_response=True)
    assert said and calls  # manually requested briefings retain normal behaviour


async def test_personal_morning_briefing_does_not_follow_recipient_during_generation(hass, freezer):
    rt, kitchen, lounge = await _personal_briefing_setup(hass, freezer)
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        hass.states.async_set("sensor.person_a_room", "Living room", {"area_id": lounge.id})
        hass.states.async_set("binary_sensor.lounge_motion", "on", {"device_class": "motion"})
        return {"data": "Morning. It's raining."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said

async def test_personal_morning_briefing_disabled_while_generation_waits(hass, freezer):
    rt, kitchen, _lounge = await _personal_briefing_setup(hass, freezer)
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        rt.options["morning_briefing"] = False
        return {"data": "Morning. It's raining."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said
    assert not rt.upkeep._told and rt.upkeep._morning_day is None


async def test_personal_morning_briefing_no_fallback_when_intended_speaker_unavailable(hass, freezer):
    rt, kitchen, _lounge = await _personal_briefing_setup(hass, freezer)
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        hass.states.async_set("assist_satellite.kitchen", "unavailable")
        return {"data": "Morning. It's raining."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said and not rt.upkeep._told and rt.upkeep._morning_day is None

async def test_personal_morning_entry_expires_even_if_tracker_keeps_reporting(hass, freezer):
    rt, kitchen, lounge = await _personal_briefing_setup(hass, freezer)
    calls = _ai(hass, "Morning. It's raining.")
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    freezer.tick(timedelta(minutes=2))
    # A continuous report is not a change of rooms.
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id, "rssi": -45})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said and not calls
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    freezer.tick(timedelta(minutes=2))
    hass.states.async_set("sensor.person_a_room", "Living room", {"area_id": lounge.id})
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said  # no new corroboration yet
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(said) == 1

async def test_personal_morning_entry_after_restart_requires_new_room_transition(hass, freezer):
    from homeassistant.util import dt as dt_util

    rt, kitchen, lounge = await _personal_briefing_setup(hass, freezer)
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    # Recreate the runtime's own start state; no candidate may survive a restart.
    rt.upkeep.async_stop()
    rt.upkeep.async_start()
    await hass.async_block_till_done(wait_background_tasks=True)
    calls = _ai(hass, "Morning. It's raining.")
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    rt.upkeep._maybe_briefing(rt, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not said and not calls
    hass.states.async_set("sensor.person_a_room", "Living room", {"area_id": lounge.id})
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(said) == 1 and rt.upkeep._morning_day == dt_util.now().date().isoformat()


async def test_real_nightly_memory_preserves_pinned_reviewed_and_conflicting_metadata(hass):
    from dataclasses import replace
    from homeassistant.util import dt as dt_util
    entry = await _setup(hass)
    rt = entry.runtime_data
    store = rt.memory
    base = store.add("The bins are collected on Friday", source="service")
    pinned = replace(base, id="11111111", pinned=True)
    pinned_copy = replace(pinned, id="22222222")
    reviewed = replace(base, id="33333333")
    second_reviewed = replace(base, id="44444444")
    other = store.add("The toaster is in the kitchen", source="service")
    distinct = [
        replace(base, id="55555555", category="person"),
        replace(base, id="66666666", source="reflection"),
        replace(base, id="77777777", tags=["rubbish"]),
        replace(base, id="88888888", expires="2099-01-02"),
        replace(base, id="99999999", links=["sensor.bins"]),
        replace(base, id="abcdef01", owner="one-person"),
        replace(base, id="abcdef02", origin="edit"),
    ]
    store._items.extend([pinned, pinned_copy, reviewed, second_reviewed, *distinct])
    store.reviewed.extend([store._pair(base, other), store._pair(reviewed, other),
                           store._pair(second_reviewed, other)])
    before = {m.id: m.as_dict() for m in store.all_items}
    rt.upkeep._nightly_memory(dt_util.utcnow())
    assert {m.id: m.as_dict() for m in store.all_items} == before


async def test_restored_unproved_suggestion_is_not_shown_as_duplicate(hass):
    entry = await _setup(hass)
    store = entry.runtime_data.memory
    a = store.add("The bins are collected on Friday")
    b = store.add("The rabbit hutch is painted green")
    c = store.add("The bins are collected on Tuesday")
    store.suggested.append(store._pair(a, b))
    assert not store.suggest(a.id, b.id)
    assert store.suggest(a.id, c.id)
    pairs = store.review()
    assert not any(p["pair"] == store._pair(a, b) for p in pairs)
    assert any(p["pair"] == store._pair(a, c) and p["kind"] == "possible" for p in pairs)
    assert store.get(a.id) is a and store.get(b.id) is b and store.get(c.id) is c


async def test_personal_morning_exact_schedule_compares_only_after_delivery(hass, freezer):
    from homeassistant.core import SupportsResponse
    from homeassistant.util import dt as dt_util

    from tests.test_background_fixtures import register_local

    rt, kitchen, lounge = await _personal_briefing_setup(hass, freezer)
    register_local(hass, rt)
    rt.options.update({"briefing_sections": ["calendar"], "briefing_calendars": ["calendar.synthetic"]})
    said = async_mock_service(hass, "assist_satellite", "announce")
    calendar_calls, ai_calls = [], []
    now = dt_util.now()

    async def calendar(call):
        calendar_calls.append(dict(call.data))
        return {"calendar.synthetic": {"events": [{"summary": "Library visit",
            "start": now.replace(hour=14, minute=0).isoformat(), "end": now.replace(hour=15, minute=0).isoformat()}]}}

    async def ai(call):
        ai_calls.append(dict(call.data))
        assert len(said) == 1 and said[0].data["entity_id"] == ["assist_satellite.kitchen"]
        return {"data": {key: True for key in call.data["structure"]}}

    hass.services.async_register("calendar", "get_events", calendar, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("ai_task", "generate_data", ai, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calendar_calls) == len(said) == 1 and "Library visit" in said[0].data["message"]
    assert [call["entity_id"] for call in ai_calls] == ["ai_task.local"]
    report = rt.ai.background_trial.report()
    stats = report["opportunities"]["today"]["briefing"]
    assert stats["deterministic_dispatched"] == stats["deterministic_matched"] == 1
    assert not report["serving"] and not report["jobs"] and rt.ai.used == 0
    hass.states.async_set("sensor.person_a_room", "Living room", {"area_id": lounge.id})
    hass.states.async_set("sensor.person_a_room", "Kitchen", {"area_id": kitchen.id})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(ai_calls) == len(calendar_calls) == len(said) == 1


@pytest.fixture(autouse=True)
def routable_long_jobs(monkeypatch):
    """These tests exercise the routing machinery with the briefing and digest, which stay on the usual AI."""
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset())


async def test_tidy_does_not_call_models_when_no_new_reviewable_pair(hass):
    from custom_components.sentient.memory import Memory, MemoryStore

    entry = await _setup(hass)
    rt = entry.runtime_data
    rows = [Memory(f"Household fact {n} about {word}", source="service") for n,word in enumerate(
        ["apples", "boats", "clocks", "doors", "eggs", "fields", "gates", "hills", "inks"])]
    rt.memory._items.extend(rows)
    assert not any(MemoryStore._review_related(a, b) for i,a in enumerate(rows) for b in rows[i+1:])
    ai = _ai(hass, {"remove": "", "merge": ""})
    result = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert result["result"] == "merged 0, removed 0"
    assert not ai


async def test_tidy_preflight_handles_reviewed_pairs_in_a_larger_household(hass):
    from custom_components.sentient.memory import Memory, MemoryStore

    entry = await _setup(hass)
    rt = entry.runtime_data
    rows = [Memory(f"Unique note {n} {word}", source="service") for n,word in enumerate(
        ["apples", "boats", "clocks", "doors", "eggs", "fields", "gates", "hills", "inks"])]
    rows += [Memory(f"Topic{n} unusual{n}", source="service") for n in range(48)]
    a = Memory("The kitchen kettle is a silver electric model", source="service")
    b = Memory("The kitchen kettle is an electric model with a fixed lid", source="service")
    rows += [a, b]
    rt.memory._items.extend(rows)
    eligible = {rt.memory._pair(x, y) for i,x in enumerate(rows) for y in rows[i+1:] if MemoryStore._review_related(x, y)}
    assert eligible == {rt.memory._pair(a, b)}
    rt.memory.reviewed.append(rt.memory._pair(a,b))
    ai = _ai(hass, {"remove": "", "merge": ""})
    before = [m.as_dict() for m in rows]
    result = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert result["result"] == "merged 0, removed 0"
    assert not ai and not rt.memory.suggested
    assert before == [m.as_dict() for m in rows]


async def test_tidy_with_full_review_queue_keeps_existing_pairs_and_avoids_ai(hass):
    from custom_components.sentient.memory import Memory

    entry = await _setup(hass)
    rt = entry.runtime_data
    a = Memory("The kitchen kettle is a silver electric model", source="service")
    b = Memory("The kitchen kettle is an electric model with a fixed lid", source="service")
    rt.memory._items.extend([a,b] + [Memory(f"House fact about topic{n}") for n in range(6)])
    rt.memory.suggested = [f"{100000+n:06x}|{200000+n:06x}" for n in range(40)]
    before = list(rt.memory.suggested)
    ai = _ai(hass, {"remove": "", "merge": f"{a.id},{b.id} => review"})
    result = await hass.services.async_call(DOMAIN, "tidy_memories", {}, blocking=True, return_response=True)
    assert result["result"] == "merged 0, removed 0"
    assert not ai and rt.memory.suggested == before
