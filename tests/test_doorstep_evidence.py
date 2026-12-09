"""One doorstep's shared evidence through real state, bell and timer entry points."""
import asyncio
from datetime import timedelta

import pytest
from homeassistant.core import SupportsResponse
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from tests.test_visitors import _ai, _setup
from tests.test_zone_visits import DOOR, ZONE

BELL = "binary_sensor.doorbell"
DELIVERY = {"kind": "delivery", "description": "A visitor holding a box", "parcel": True}
PRESENT = {"parcel_left": True, "description": "A small box"}
VISITOR = {"kind": "visitor", "description": "A visitor at the door"}


async def _house(hass, *, zones=True, **options):
    hass.states.async_set(ZONE, "off")
    hass.states.async_set(DOOR, "off")
    return await _setup(hass, doorstep_sensors=[ZONE], zone_door_sensors=[DOOR], zone_visits=zones, **options)


async def _state(hass, entity, state):
    hass.states.async_set(entity, state)
    await hass.async_block_till_done()


async def _advance(hass, freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _tasks(calls):
    return [c.data["task_name"] for c in calls if c.data["task_name"] in (
        "Sentient: who's at the door", "Sentient: anything left on the doorstep?", "Sentient: parcel left?",
    )]


@pytest.mark.parametrize("order", [(ZONE, BELL), (BELL, ZONE)])
async def test_same_visit_records_ring_and_uses_one_initial_look(hass, order):
    entry = await _house(hass)
    calls = _ai(hass, [VISITOR])
    for entity in order:
        await _state(hass, entity, "on")
    visits = list(entry.runtime_data.visitors.log)
    assert len(_tasks(calls)) == len(visits) == 1
    assert visits[0]["doorbell_pressed"] and visits[0]["description"] == VISITOR["description"]


async def test_ring_after_departure_cancels_the_older_settle_check(hass, freezer):
    entry = await _house(hass, zones=False)
    calls = _ai(hass, [DELIVERY, PRESENT])
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _state(hass, ZONE, "on")
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 3)
    await _state(hass, BELL, "on")
    await _advance(hass, freezer, 10)
    assert _tasks(calls) == ["Sentient: who's at the door"] and not said
    await _advance(hass, freezer, 175)
    assert _tasks(calls) == ["Sentient: who's at the door", "Sentient: parcel left?"]
    assert len(entry.runtime_data.visitors.log) == 1 and entry.runtime_data.visitors.log[0]["parcel_left"]
    assert len(said) == 1


async def test_distinct_occupancy_cancels_older_attribution(hass, freezer):
    entry = await _house(hass)
    calls = _ai(hass, [DELIVERY, DELIVERY, PRESENT])
    say = async_mock_service(hass, "assist_satellite", "announce")
    await _state(hass, ZONE, "on")
    first = entry.runtime_data.visitors.log[0]
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 20)
    await _state(hass, ZONE, "on")
    second = entry.runtime_data.visitors.log[0]
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 165)
    assert first is not second and len(_tasks(calls)) == 2
    await _advance(hass, freezer, 15)
    assert len(_tasks(calls)) == 3 and len(say) == 1
    assert second["parcel_left"] and not first["parcel_left"]


async def test_late_parcel_is_checked_after_the_doorstep_clears(hass, freezer):
    entry = await _house(hass)
    calls = _ai(hass, [DELIVERY, PRESENT])
    say = async_mock_service(hass, "assist_satellite", "announce")
    await _state(hass, ZONE, "on")
    await _state(hass, BELL, "on")
    await _advance(hass, freezer, 181)
    assert len(_tasks(calls)) == 1 and not say
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 11)
    assert len(_tasks(calls)) == 2 and len(say) == 1
    assert entry.runtime_data.visitors.log[0]["parcel_left"]


@pytest.mark.parametrize("response", [{}, {"parcel_left": None}, {"parcel_left": "false"}])
async def test_missing_or_invalid_parcel_evidence_keeps_last_observation(hass, freezer, response):
    entry = await _house(hass, zones=False)
    visitors = entry.runtime_data.visitors
    visitors.parcel_waiting = True
    calls = _ai(hass, [response, {"parcel_left": False}])
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _state(hass, ZONE, "on")
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 11)
    assert len(_tasks(calls)) == 1 and visitors.parcel_waiting and not visitors.log and not said
    await _state(hass, ZONE, "on")
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 11)
    assert len(_tasks(calls)) == 2 and not visitors.parcel_waiting and not visitors.log and not said


@pytest.mark.parametrize("ending", ["unavailable", "expired", "configure", "unload", "forget"])
async def test_stale_or_cancelled_late_look_never_spends_budget(hass, freezer, ending):
    if ending == "forget":
        from custom_components.sentient.privacy import async_forget_recent

    entry = await _house(hass)
    calls = _ai(hass, [DELIVERY, PRESENT])
    visitors = entry.runtime_data.visitors
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _state(hass, ZONE, "on")
    if ending != "expired":
        await _state(hass, ZONE, "off")
    if ending == "unavailable":
        await _state(hass, ZONE, "unavailable")
    elif ending == "configure":
        visitors.configure({**visitors.options, "door_camera": "camera.other"})
    elif ending == "unload":
        assert await hass.config_entries.async_unload(entry.entry_id)
    elif ending == "forget":
        result = await async_forget_recent(entry.runtime_data)
        assert result["visitors"] == 1
    await _advance(hass, freezer, 301)
    assert len(_tasks(calls)) == 1 and not said
    assert not any(row["parcel_left"] for row in visitors.log)


async def test_chime_is_immediate_while_same_visit_vision_is_pending(hass):
    entry = await _house(hass)
    rt = entry.runtime_data
    rt.announcements.items.upsert({"name": "Doorbell", "entity": BELL, "messages": "Doorbell pressed."})
    entered, release, chimed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    requests, speech = [], []

    async def generate(call):
        requests.append(call)
        entered.set()
        await release.wait()
        return {"data": VISITOR}

    async def announce(call):
        speech.append(call.data["message"])
        chimed.set()

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("assist_satellite", "announce", announce)
    hass.states.async_set(ZONE, "on")
    try:
        await asyncio.wait_for(entered.wait(), 2)
        hass.states.async_set(BELL, "on")
        await asyncio.wait_for(chimed.wait(), 2)
        assert not rt.visitors.log
    finally:
        release.set()
    await hass.async_block_till_done()
    assert speech == ["Doorbell pressed."] and len(requests) == len(rt.visitors.log) == 1
    assert rt.visitors.log[0]["doorbell_pressed"]


async def test_inflight_parcel_reply_is_discarded_when_new_visit_begins(hass, freezer):
    entry = await _house(hass)
    visitors = entry.runtime_data.visitors
    started, release = asyncio.Event(), asyncio.Event()
    requests = []
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        requests.append(call.data["task_name"])
        if call.data["task_name"] == "Sentient: parcel left?":
            started.set()
            await release.wait()
            return {"data": PRESENT}
        return {"data": DELIVERY if len(requests) == 1 else VISITOR}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    await _state(hass, ZONE, "on")
    row = visitors.log[0]
    await _state(hass, ZONE, "off")
    freezer.tick(timedelta(seconds=181))
    async_fire_time_changed(hass)
    try:
        await asyncio.wait_for(started.wait(), 2)
        hass.states.async_set(ZONE, "on")
        # Let the state listeners update the visit before the old provider can reply.
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    finally:
        release.set()
    await hass.async_block_till_done()
    assert requests == ["Sentient: who's at the door", "Sentient: parcel left?", "Sentient: who's at the door"]
    assert len(visitors.log) == 2 and not row["parcel_left"] and not visitors.parcel_waiting and not said


async def test_a_last_seen_parcel_is_not_attributed_to_a_later_caller(hass, freezer):
    entry = await _house(hass)
    visitors = entry.runtime_data.visitors
    visitors.parcel_waiting = True
    calls = _ai(hass, [DELIVERY, PRESENT])
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _state(hass, ZONE, "on")
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 181)
    assert len(_tasks(calls)) == 2 and visitors.parcel_waiting and not said
    assert not visitors.log[0]["parcel_left"]


async def test_late_check_waits_when_departure_is_just_before_it_due(hass, freezer):
    await _house(hass)
    calls = _ai(hass, [DELIVERY, PRESENT])
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _state(hass, ZONE, "on")
    await _advance(hass, freezer, 179)
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 2)
    assert len(_tasks(calls)) == 1 and not said
    await _advance(hass, freezer, 11)
    assert len(_tasks(calls)) == 2 and len(said) == 1


async def test_reconfiguration_discards_an_inflight_visitor_look(hass):
    entry = await _house(hass)
    visitors = entry.runtime_data.visitors
    started, release = asyncio.Event(), asyncio.Event()

    async def generate(_call):
        started.set()
        await release.wait()
        return {"data": DELIVERY}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set(ZONE, "on")
    try:
        await asyncio.wait_for(started.wait(), 2)
        visitors.configure({**visitors.options, "door_camera": "camera.other"})
    finally:
        release.set()
    await hass.async_block_till_done()
    assert not visitors.log and not visitors.parcel_waiting
