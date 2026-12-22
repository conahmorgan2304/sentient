"""Trust levels: just do it, say then do, or ask first — and offering to stop asking after a run of yeses."""

from datetime import timedelta
from copy import deepcopy

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.learning import Routine

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    hass.states.async_set("assist_satellite.kitchen", "idle", {"friendly_name": "Kitchen", "supported_features": 3})
    hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"})
    hass.states.async_set("cover.garage", "closed", {"friendly_name": "Garage door", "device_class": "garage"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    lamp = deepcopy(LAMP)
    entry.runtime_data.learner.routines[lamp.id] = lamp
    return entry


LAMP = Routine("light.lamp", "lamp", "on", 1140, "every day", 0.9, 12, 3.0, adopted=True)


async def test_just_do_it_is_the_default(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    on = async_mock_service(hass, "light", "turn_on")
    said = async_mock_service(hass, "assist_satellite", "announce")
    await entry.runtime_data.learner._async_do(entry.runtime_data.learner.get(LAMP.id))
    assert on and not said


async def test_say_then_do(hass: HomeAssistant) -> None:
    entry = await _setup(hass, trust_lights="tell")
    on = async_mock_service(hass, "light", "turn_on")
    said = async_mock_service(hass, "assist_satellite", "announce")
    await entry.runtime_data.learner._async_do(entry.runtime_data.learner.get(LAMP.id))
    await hass.async_block_till_done()
    assert on and said[0].data["message"] == "Putting the lamp on."


async def test_ask_first_and_offer_to_stop_asking(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass, trust_lights="ask")
    rt = entry.runtime_data
    on = async_mock_service(hass, "light", "turn_on")
    asked = async_mock_service(hass, "assist_satellite", "start_conversation")
    for n in range(5):
        freezer.tick(timedelta(days=1))
        await rt.learner._async_do(entry.runtime_data.learner.get(LAMP.id))
        assert asked[-1].data["start_message"] == "Shall I put the lamp on?" and len(on) == n  # not before a yes
        assert await rt.speech.async_take_answer("assist_satellite.kitchen", "yes please") == "Request sent."
        assert len(on) == n + 1
    [finding] = rt.trust.findings()
    added = rt.proposals.refresh([finding])
    assert added[0]["change"].startswith("Stop asking before the lights")
    rt.proposals.answer(added[0]["id"], True)
    await hass.async_block_till_done()
    assert entry.options["trust_lights"] == "tell"


async def test_garage_always_asks(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    assert entry.runtime_data.trust.level("cover.garage") == "ask"
    assert entry.runtime_data.trust.level("light.lamp") == "do"


async def _done_then_put_back(hass, rt, *, by=None) -> None:
    """The house puts the lamp on by itself, then (within a minute) it goes back off."""
    from homeassistant.core import Context

    hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"})
    await hass.async_block_till_done()
    await rt.learner._async_do(rt.learner.get(LAMP.id))
    hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    await hass.async_block_till_done()
    hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp", "brightness": 200})  # an attribute update
    hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"}, context=by or Context(user_id="person"))
    await hass.async_block_till_done()


# with "Earn its freedom" off, step-downs are only suggested; with it on they happen at once (tests/test_freedom.py)
async def test_put_back_on_two_days_suggests_one_rung_more_caution(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass, earned_freedom=False)
    rt = entry.runtime_data
    async_mock_service(hass, "light", "turn_on")
    for _ in range(3):  # three on the same day: not yet
        await _done_then_put_back(hass, rt)
        freezer.tick(timedelta(minutes=5))
    assert [f for f in rt.trust.findings() if f["kind"] == "trust_down"] == []
    freezer.tick(timedelta(days=1))
    await _done_then_put_back(hass, rt)
    [finding] = [f for f in rt.trust.findings() if f["kind"] == "trust_down"]
    assert finding["about"] == "lights" and finding["suggest"] == "tell"  # do -> tell, never straight to ask
    [added] = rt.proposals.refresh([finding])
    assert added["change"] == "Say what I'm doing with the lights before I do it"
    assert entry.options.get("trust_lights", "do") == "do"  # nothing changes by itself
    rt.proposals.answer(added["id"], True)
    await hass.async_block_till_done()
    assert entry.options["trust_lights"] == "tell" and "lights" not in rt.trust.reversals


async def test_a_no_starts_counting_afresh(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass, earned_freedom=False)
    rt = entry.runtime_data
    async_mock_service(hass, "light", "turn_on")
    for _ in range(3):
        await _done_then_put_back(hass, rt)
        freezer.tick(timedelta(days=1))
    [finding] = [f for f in rt.trust.findings() if f["kind"] == "trust_down"]
    [added] = rt.proposals.refresh([finding])
    assert rt.proposals.answer(added["id"], False) == {"changed": False}
    assert entry.options.get("trust_lights", "do") == "do" and rt.trust.findings() == []


async def test_automations_and_late_changes_are_not_reversals(hass: HomeAssistant, freezer) -> None:
    from homeassistant.core import Context

    entry = await _setup(hass)
    rt = entry.runtime_data
    async_mock_service(hass, "light", "turn_on")
    for _ in range(3):  # an automation turning it off is not a person
        await _done_then_put_back(hass, rt, by=Context(parent_id="automation-run"))
        freezer.tick(timedelta(days=1))
    for _ in range(3):  # turned off long after
        hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"})
        await rt.learner._async_do(rt.learner.get(LAMP.id))
        hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"}, context=Context(user_id="person"))
        await hass.async_block_till_done()
        freezer.tick(timedelta(days=1))
    assert rt.trust.reversals == {}


async def test_already_asking_gets_no_step_down_and_level_changes_reset(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass, earned_freedom=False)
    rt = entry.runtime_data
    async_mock_service(hass, "light", "turn_on")
    for _ in range(3):
        await _done_then_put_back(hass, rt)
        freezer.tick(timedelta(days=1))
    hass.config_entries.async_update_entry(entry, options={**entry.options, "trust_lights": "tell"})
    await hass.async_block_till_done()
    rt = entry.runtime_data
    # what was put back at "do" doesn't count against "tell"
    assert [f for f in rt.trust.findings() if f["kind"] == "trust_down"] == []
    hass.config_entries.async_update_entry(entry, options={**entry.options, "trust_lights": "ask"})
    await hass.async_block_till_done()
    assert [f for f in entry.runtime_data.trust.findings() if f["kind"] == "trust_down"] == []


async def test_reversals_survive_a_restart(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass, earned_freedom=False)
    rt = entry.runtime_data
    async_mock_service(hass, "light", "turn_on")
    for _ in range(3):
        await _done_then_put_back(hass, rt)
        freezer.tick(timedelta(days=1))
    rt.trust._store.async_delay_save(lambda: {"yes_run": rt.trust.yes_run, "reversals": rt.trust.reversals}, 0)
    await hass.async_block_till_done()
    await rt.trust._store._async_handle_write_data()
    from custom_components.sentient.trust import Trust

    again = Trust(hass, entry.entry_id, entry.options, lambda: rt)
    await again.async_start()
    assert [f["about"] for f in again.findings() if f["kind"] == "trust_down"] == ["lights"]
    again.async_stop()
