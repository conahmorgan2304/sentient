"""Where somebody is, passed on to the open 3D house pages: from Frigate's own events, only what may be seen, kept nowhere."""
from __future__ import annotations

import json
import time
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.sentient.const import CONF_DASHBOARD, CONF_DASHBOARD_HOUSE, CONF_DASHBOARD_HOUSE_CAMERAS, DOMAIN, HOUSE_PARTS
from custom_components.sentient.live_people import LivePeople, foot
from custom_components.sentient.security_events import CONF_HIDDEN_ZONES, SecurityEvents

ON = {CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE: True}


def person(who: str = "1.5-abc", box=(900, 300, 1000, 800), ago: float = 0.2, **more) -> dict:
    now = time.time()
    return {"id": who, "camera": "yard", "label": "person", "false_positive": False, "start_time": now - 5, "frame_time": now - ago, "end_time": None,
            "box": list(box), "path_data": [[[0.25, 0.5], now - ago - 1]], "sub_label": "Somebody", "entered_zones": [], "current_zones": [], **more}


def test_the_feet_are_the_middle_of_the_bottom_of_the_box() -> None:
    at, when = foot(person(), (2000, 1000))
    assert at == [0.475, 0.8] and when is not None
    assert foot(person(), None)[0] == [0.25, 0.5]  # the picture's size isn't known yet: Frigate's own last point
    assert foot(person(box=(1, 2, 3, 5000)), (2000, 1000))[0][1] == 1  # never outside the picture
    for bad in ({"box": None, "path_data": []}, {"box": [1, 2], "path_data": [["x", 1]]}, {"box": ["a", 1, 2, 3], "path_data": [[[2, 0.5], 1]]}):
        assert foot({**person(), **bad}, (2000, 1000)) is None


def test_a_page_is_told_who_is_there_and_every_change_until_they_go() -> None:
    live, told = LivePeople(ON, lambda: False), []
    live.know({"yard": {"detect": {"width": 2000, "height": 1000}}, "odd": {"detect": {"width": 0}}, "none": None})
    live.take(person(), "yard", shown=True, over=False)
    leave = live.subscribe(told.append, lambda entity: entity == "camera.yard")
    first = told.pop()["people"][0]
    assert {k: first[k] for k in ("id", "camera", "at", "ratio")} == {"id": "1.5-abc", "camera": "camera.yard", "at": [0.475, 0.8], "ratio": 0.5}
    assert 0 <= first["ago"] < 2 and set(first) == {"id", "camera", "at", "ratio", "ago"}, "no name, nothing else about them"
    live.take(person(box=(1000, 300, 1100, 900)), "yard", shown=True, over=False)
    live.take(person(box=(0, 0, 10, 10), ago=30), "yard", shown=True, over=False)  # late: it doesn't walk them backwards
    assert [row["people"][0]["at"] for row in told] == [[0.525, 0.9]]
    live.take({**person("2.5-car"), "label": "car"}, "yard", shown=True, over=False)
    live.take({**person("3.5-no"), "false_positive": True}, "yard", shown=True, over=False)
    live.take(person("4.5-shed"), "shed", shown=True, over=False)  # a camera this person may not see
    assert len(told) == 1
    live.take(person(), "yard", shown=True, over=True)
    assert told[-1]["people"][0]["over"] is True and "hidden" not in told[-1]["people"][0]
    leave()
    live.take(person("5.5-b"), "yard", shown=True, over=False)
    assert len(told) == 2


def test_nobody_is_shown_in_a_hidden_zone_with_guests_or_when_it_is_off() -> None:
    guests, told = [], []
    live = LivePeople(ON, lambda: bool(guests))
    live.subscribe(told.append, lambda _entity: True)
    told.clear()
    live.take(person(), "yard", shown=False, over=False)
    assert not told
    live.take(person(), "yard", shown=True, over=False)
    live.take(person(), "yard", shown=False, over=False)
    assert told[-1]["people"][0]["hidden"] is True
    live.take(person(), "yard", shown=True, over=False)
    guests.append(1)
    live.take(person(), "yard", shown=True, over=False)
    assert told[-1] == {"clear": True}
    guests.clear()
    live.take(person(), "yard", shown=True, over=False)
    live.configure({**ON, HOUSE_PARTS["people"]: False})
    assert told[-1] == {"clear": True} and not live.on
    for off in ({CONF_DASHBOARD: False}, {CONF_DASHBOARD_HOUSE: False}, {CONF_DASHBOARD_HOUSE_CAMERAS: False}):
        assert not LivePeople({**ON, **off}, lambda: False).on
    live.configure(ON)
    live.stop()
    assert told[-1] == {"stopped": True}


async def test_from_mqtt_to_the_page_and_off_again(hass: HomeAssistant, hass_ws_client, mqtt_mock) -> None:
    """The real path: Frigate's message, Sentient, the open page."""
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={
        **ON, CONF_HIDDEN_ZONES: ["yard/street"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    events = entry.runtime_data.security_events
    events.live.know({"yard": {"detect": {"width": 2000, "height": 1000}}})
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "sentient/house/people"})
    assert (await client.receive_json())["success"] is True
    assert (await client.receive_json())["event"] == {"people": []}

    async def frigate(kind: str, **more) -> None:
        async_fire_mqtt_message(hass, "frigate/events", json.dumps({"type": kind, "before": {}, "after": person(**more)}))
        await hass.async_block_till_done()

    await frigate("new")
    assert (await client.receive_json())["event"]["people"][0]["at"] == [0.475, 0.8]
    await frigate("update", entered_zones=["path", "street"], current_zones=["street"])  # out on the street now
    assert (await client.receive_json())["event"]["people"][0]["hidden"] is True
    await frigate("update", entered_zones=["path", "street"], current_zones=["path"])
    assert "over" not in (await client.receive_json())["event"]["people"][0]
    await frigate("end", end_time=time.time())
    assert (await client.receive_json())["event"]["people"][0]["over"] is True
    assert not events.live._people
    # A new track explicitly rejected by Frigate must vanish from the open page,
    # without a last-known-person marker, even when the end is a false positive.
    await frigate("new", who="rejected-event")
    assert (await client.receive_json())["event"]["people"][0]["id"] == "rejected-event"
    await frigate("end", who="rejected-event", false_positive=True, end_time=time.time())
    rejected = (await client.receive_json())["event"]["people"][0]
    assert rejected["over"] and rejected["hidden"]
    assert not events.live._people
    await frigate("update", who="stale-event", ago=900)
    assert not events.live._people
    assert not any("at" in row or "box" in row for row in events.items.values()), "where they stood isn't kept"

    hass.config_entries.async_update_entry(entry, options={**entry.options, HOUSE_PARTS["people"]: False})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not events.live.on and not events.live._people
    await client.send_json({"id": 2, "type": "sentient/house/people"})
    assert (await client.receive_json())["error"]["code"] == "not_enabled"
    hass.config_entries.async_update_entry(entry, options={**entry.options, HOUSE_PARTS["people"]: True})
    await hass.async_block_till_done(wait_background_tasks=True)
    await client.send_json({"id": 3, "type": "sentient/house/people"})
    assert (await client.receive_json())["success"] is True
    await client.receive_json()
    await frigate("new")
    assert (await client.receive_json())["event"]["people"], "and heard again as soon as it is back on"


async def test_the_picture_sizes_come_from_frigate(hass: HomeAssistant, aioclient_mock) -> None:
    events = SecurityEvents(hass, "x", ON, lambda: SimpleNamespace(speech=SimpleNamespace(guest_mode=False)))
    aioclient_mock.get("http://frigate.test/api/config", json={"cameras": {"yard": {"zones": {}, "detect": {"width": 1920, "height": 2160}}}})
    with patch("custom_components.sentient.security_events.frigate_url", return_value="http://frigate.test"):
        await events._async_zoned()
    assert events.live.sizes == {"yard": (1920, 2160)}


def test_stale_frame_does_not_become_a_fresh_position_and_rejection_retires_track():
    live, told = LivePeople(ON, lambda: False), []
    live.know({"yard": {"detect": {"width": 2000, "height": 1000}}})
    live.subscribe(told.append, lambda _entity: True)
    told.clear()
    live.take(person(ago=900), "yard", shown=True, over=False)
    live.take({**person(), "frame_time": None}, "yard", shown=True, over=False)
    assert not live._people and not told
    live.take(person(), "yard", shown=True, over=False)
    live.take({**person(), "false_positive": True}, "shed", shown=True, over=True)
    assert live._people
    live.take({**person(), "false_positive": True}, "yard", shown=True, over=True)
    assert not live._people
    assert told[-1]["people"][0]["hidden"] and told[-1]["people"][0]["over"]
