"""Learning from a household's yes and no: an offer always accepted can become automatic, and a light switched off at the
wall counts as putting it back.

22 Dec, one house: every trust count stood at 0 although people answered offers most days, and a motion light had been
switched off by hand three times that evening without any learner seeing it.
"""

from datetime import datetime, timedelta

import pytest

from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.sentient import adapt
from custom_components.sentient.offers import can_be_automatic
from tests.test_lists import _setup, _t

MOTION, KETTLE, SPEAKER = "binary_sensor.kitchen_motion", "switch.kettle", "assist_satellite.kitchen"
ON = [{"action": "switch.turn_on", "target": {"entity_id": KETTLE}, "data": {}}]


class House:
    def __init__(self, hass, freezer, entry) -> None:
        self.hass, self.freezer, self.rt = hass, freezer, entry.runtime_data
        self.asked = async_mock_service(hass, "assist_satellite", "start_conversation")
        self.said = async_mock_service(hass, "assist_satellite", "announce")
        self.on = async_mock_service(hass, "switch", "turn_on")
        self.offer = self.rt.lists["offers"].upsert({
            "name": "Brew", "areas": [entry.kitchen], "times": "08:00-20:00", "idle_entity": KETTLE, "idle_minutes": 45,
            "questions": "Would you like a brew?\nFancy a brew? Shall I put the kettle on?", "actions": ON, "cooldown_hours": 2})

    async def walk_in(self, day: int, hour: int = 9) -> None:
        self.freezer.move_to(dt_util.as_utc(_t(day, hour, 0)))
        self.hass.states.async_set(MOTION, "off", {"device_class": "motion"})
        self.hass.states.async_set(MOTION, "on", {"device_class": "motion"})
        await self.hass.async_block_till_done()

    async def answer(self, words: str):
        out = await self.rt.speech.async_take_answer(SPEAKER, words)
        await self.hass.async_block_till_done()
        return out

    async def five_yeses(self) -> None:
        for day in range(5, 10):
            await self.walk_in(day)
            assert await self.answer("yes")


@pytest.fixture
async def house(hass: HomeAssistant, freezer):
    freezer.move_to(dt_util.as_utc(_t(4, 9, 0)))
    hass.states.async_set(KETTLE, "off")
    return House(hass, freezer, await _setup(hass))


async def test_after_five_yeses_it_asks_once_and_a_yes_makes_it_automatic(house) -> None:
    await house.five_yeses()
    assert len(house.on) == 5 and not house.offer.get("auto")
    await house.walk_in(10)
    question = house.asked[-1].data["start_message"]
    assert question == "You've said yes to this 5 times running. Shall I put the kettle on from now on, without asking?"
    reply = await house.answer("yes")
    assert "from now on" in str(reply) and house.offer["auto"] is True and len(house.on) == 6
    questions = len(house.asked)
    await house.walk_in(11)
    assert len(house.asked) == questions and len(house.on) == 7  # done, not asked
    assert house.said[-1].data["message"] == "I'll put the kettle on."
    assert any("without asking" in str(i.get("detail")) for i in house.rt.timeline.items)
    await house.walk_in(11, 10)
    assert len(house.on) == 7  # the offer's own gap still holds


async def test_no_to_that_keeps_it_asking_and_it_isnt_brought_up_again_soon(house) -> None:
    await house.five_yeses()
    await house.walk_in(10)
    await house.answer("no")
    assert not house.offer.get("auto") and len(house.on) == 5
    assert not house.rt.feedback.offers_blocked(f"offer:{house.offer['id']}")  # not a no to a brew
    await house.walk_in(10, 14)
    assert "from now on" not in house.asked[-1].data["start_message"]


async def test_a_no_in_between_or_all_in_one_day_isnt_enough(house) -> None:
    for day in range(5, 9):
        await house.walk_in(day)
        await house.answer("yes")
    await house.walk_in(9)
    await house.answer("no")
    await house.walk_in(11)
    assert "from now on" not in house.asked[-1].data["start_message"]
    house.offer.update(yes_run=0, yes_days=[])
    for hour in (9, 11, 13, 15, 17):
        await house.walk_in(12, hour)
        await house.answer("yes")
    await house.walk_in(12, 19)
    assert house.offer["yes_run"] == 5 and "from now on" not in house.asked[-1].data["start_message"]


async def _automatic(house) -> None:
    house.offer.update(auto=True)
    await house.walk_in(10)
    assert len(house.on) == 1
    house.hass.states.async_set(KETTLE, "on")
    await house.hass.async_block_till_done()


async def test_switching_it_straight_back_off_hands_it_back(house, hass_admin_user) -> None:
    await _automatic(house)
    house.hass.states.async_set(KETTLE, "off", context=Context(user_id=hass_admin_user.id))
    await house.hass.async_block_till_done()
    assert house.offer["auto"] is False and house.offer["yes_run"] == 0
    assert house.rt.freedom.jobs["switches"]["bad"] == 1
    house.freezer.tick(timedelta(hours=3))
    await house.walk_in(11)
    assert house.asked and len(house.on) == 1  # it asks again


async def test_the_kettle_clicking_off_by_itself_is_not_a_no(house) -> None:
    await _automatic(house)
    house.hass.states.async_set(KETTLE, "off")
    await house.hass.async_block_till_done()
    assert house.offer["auto"] is True
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    house.freezer.tick(timedelta(minutes=3))
    async_fire_time_changed(house.hass)
    await house.hass.async_block_till_done()
    assert house.rt.freedom.jobs["switches"]["good"] == 1


@pytest.mark.parametrize("why", ["switched off", "ask first", "changed"])
async def test_automatic_only_while_it_is_allowed(house, why) -> None:
    house.offer.update(auto=True)
    if why == "switched off":
        house.rt.options["offers_from_now_on"] = False
    elif why == "ask first":
        house.rt.options["trust_switches"] = "ask"
    else:
        other = [{**ON[0], "target": {"entity_id": "switch.toaster"}}]
        house.rt.lists["offers"].upsert(house.rt.offers.edited(house.offer, {**house.offer, "actions": other}))
    await house.walk_in(10)
    assert len(house.asked) == 1 and not house.on


async def test_an_old_form_saved_late_keeps_the_count(house) -> None:
    old_form = dict(house.offer)
    house.offer.update(yes_run=4, yes_days=["a", "b"])
    saved = house.rt.offers.edited(house.offer, {**old_form, "times": "08:00-12:00", "yes_run": 0})
    assert saved["yes_run"] == 4 and saved["yes_days"] == ["a", "b"] and saved["times"] == "08:00-12:00"


@pytest.mark.parametrize(("actions", "ok"), [
    (ON, True),
    ([{"action": "climate.set_temperature", "target": {"entity_id": "climate.hall"}, "data": {"temperature": 20}}], True),
    ([{"action": "light.turn_on", "data": {"entity_id": ["light.a", "light.b"]}}], True),
    ([{"action": "lock.unlock", "target": {"entity_id": "lock.front"}}], False),
    ([{"action": "alarm_control_panel.alarm_disarm", "target": {"entity_id": "alarm_control_panel.home"}}], False),
    ([{"action": "cover.open_cover", "target": {"entity_id": "cover.garage"}}], False),
    ([{"action": "script.turn_on", "target": {"entity_id": "script.anything"}}], False),  # can't be seen into
    ([{"action": "switch.turn_on", "target": {"area_id": "kitchen"}}], False),
    ([{"action": "switch.turn_on", "target": {"entity_id": "lock.front"}}], False),
    ([{"action": "switch.turn_on", "target": {"entity_id": "{{ x }}"}}], False),
    ([{"choose": []}], False),
    ([], False),
])
async def test_only_plain_everyday_devices_can_be_automatic(hass: HomeAssistant, actions, ok) -> None:
    hass.states.async_set("cover.garage", "closed", {"device_class": "garage"})
    assert can_be_automatic(hass, actions) is ok


# ----- a light switched off at the wall ----------------------------------------------------------------------
def _row(ts, new, cause, who=None, entity="light.boys"):
    return {"ts": ts, "entity": entity, "name": "Boys", "old": "off" if new == "on" else "on", "new": new, "cause": cause, "who": who}


def _evenings(delays, entity="light.boys", cause="device"):
    rows = []
    for n, delay in enumerate(delays):
        at = datetime(2026, 12, 1 + n, 21, 0, tzinfo=dt_util.get_default_time_zone()).timestamp()
        rows += [_row(at, "on", "sentient", "motion lights", entity), _row(at + delay, "off", cause, entity=entity)]
    return rows


def test_a_light_switched_off_by_hand_three_evenings_running_counts() -> None:
    found = adapt.put_backs(adapt.acts(_evenings([12, 40, 25])))
    assert len(found) == 1 and found[0]["days"] == 3 and found[0]["unsigned"] == 3
    assert adapt.put_backs(adapt.acts(_evenings([12, 40, 25], cause="person")))[0]["unsigned"] == 0


@pytest.mark.parametrize(("delays", "entity"), [
    ([60, 61, 60], "light.boys"),  # always the same: the light's own timer
    ([0.5, 1, 0.8], "light.boys"),  # a bulb settling
    ([12, 40, 25], "switch.pump"),  # switches do this by themselves
    ([12, 40], "light.boys"),
])
def test_a_device_changing_by_itself_still_does_not(delays, entity) -> None:
    assert adapt.put_backs(adapt.acts(_evenings(delays, entity))) == []


# ----- the good and bad tally --------------------------------------------------------------------------------
def _reaction(rt, entity, cause):
    now = dt_util.utcnow().timestamp()
    domain = entity.split(".")[0]
    rows = [{**_row(now - 20, "on", "sentient", "x", entity), "domain": domain}, {**_row(now, "off", cause, entity=entity), "domain": domain}]
    rt.brain.ledger.recent.extend(rows)
    rt.brain._reaction(rows[1])


async def test_a_switch_changing_itself_back_is_not_a_bad_mark(house) -> None:
    brain = house.rt.brain
    _reaction(house.rt, "switch.tablet_screen", "device")
    assert brain.outcomes["bad"] == []
    _reaction(house.rt, "light.boys", "device")
    _reaction(house.rt, "switch.fan", "person")
    async_fire_time_changed(house.rt.brain.hass, dt_util.utcnow() + timedelta(seconds=7))
    await house.rt.brain.hass.async_block_till_done()
    assert len(brain.outcomes["bad"]) == 2


async def test_a_yes_to_an_offer_counts_as_good(house) -> None:
    await house.walk_in(5)
    await house.answer("yes")
    assert len(house.rt.brain.outcomes["good"]) == 1
    await house.walk_in(5, 12)
    await house.answer("no")
    assert len(house.rt.brain.outcomes["good"]) == 1
