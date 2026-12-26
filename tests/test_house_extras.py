"""What the 3D house asks for: jobs due, what a routine would change, and notes pinned to a room."""

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import CONF_DASHBOARD, CONF_DASHBOARD_HOUSE, DOMAIN, HOUSE_PARTS


@pytest.fixture
async def house(hass: HomeAssistant, hass_ws_client):
    """A set-up home, and a way to ask it things as the page does."""
    hass.states.async_set("light.lounge", "off", {"friendly_name": "Lounge", "supported_color_modes": ["brightness"]})
    hass.states.async_set("switch.kettle", "off", {"friendly_name": "Kettle"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE: True, "persona": "Nova"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    rt.shortcuts.upsert({"name": "Film night", "actions": [
        {"action": "light.turn_on", "target": {"entity_id": "light.lounge"}, "data": {"brightness_pct": 20}}, {"delay": "00:00:05"}]})
    rt.shortcuts.upsert({"name": "Only talks", "actions": [{"delay": "00:00:05"}]})
    rt.lists["maintenance"].upsert({"name": "Descale kettle", "entity": "switch.kettle", "every_days": 7, "last_done": "2020-01-01"})
    client, count = await hass_ws_client(hass), 0

    async def ask(kind: str, **more):
        nonlocal count
        count += 1
        await client.send_json({"id": count, "type": kind, **more})
        return await client.receive_json()

    async def switch(part: str, on: bool) -> None:
        hass.config_entries.async_update_entry(entry, options={**entry.options, HOUSE_PARTS.get(part, part): on})
        await hass.async_block_till_done()

    return ask, switch, entry


async def test_a_routine_is_described_and_never_run(hass: HomeAssistant, house) -> None:
    ask, _switch, _entry = house
    calls = async_mock_service(hass, "light", "turn_on")
    result = (await ask("sentient/house/extras"))["result"]
    assert [row["name"] for row in result["routines"]] == ["Film night"]  # one that changes nothing has nothing to show
    film = result["routines"][0]
    assert film["changes"] == [{"entity_id": "light.lounge", "state": "on", "brightness_pct": 20}]
    assert film["kind"] == "routine" and film["unsure"] >= 1  # the delay can't be drawn, and that is said
    assert result["jobs"][0]["name"] == "Descale kettle" and result["jobs"][0]["entity_id"] == "switch.kettle"
    assert not calls


async def test_what_is_switched_off_or_private_is_not_sent(hass: HomeAssistant, house) -> None:
    ask, switch, entry = house
    await switch("troubles", False)
    assert set((await ask("sentient/house/extras"))["result"]) == {"routines"}
    await switch("routines", False)
    assert (await ask("sentient/house/extras"))["result"] == {}
    await switch("routines", True)
    entry.runtime_data.speech.guest_mode = True
    assert (await ask("sentient/house/extras"))["result"] == {}
    assert (await ask("sentient/house/note", text="Hello", room="r0"))["success"] is False
    entry.runtime_data.speech.guest_mode = False
    await switch(CONF_DASHBOARD_HOUSE, False)
    assert (await ask("sentient/house/extras"))["result"] == {}


async def test_a_note_is_pinned_kept_and_taken_down_again(hass: HomeAssistant, house) -> None:
    ask, switch, entry = house
    memory = entry.runtime_data.memory
    ours = memory.add("The boiler was serviced in May", "note")
    note = (await ask("sentient/house/note", text="  Bulb is a GU10 ", room="r0", area="kitchen"))["result"]["note"]
    kept = memory.get(note["id"])
    assert kept.text == "Bulb is a GU10" and {"house:r0", "area:kitchen"} <= set(kept.links)
    await switch("notes", False)  # hidden, not lost
    assert (await ask("sentient/house/note/remove", note=note["id"]))["success"] is False
    assert memory.get(note["id"]) is not None
    await switch("notes", True)
    assert (await ask("sentient/house/note/remove", note=ours.id))["result"] == {"removed": False}  # only what was pinned here
    assert memory.get(ours.id) is not None
    assert (await ask("sentient/house/note/remove", note=note["id"]))["result"] == {"removed": True}
    assert memory.get(note["id"]) is None
