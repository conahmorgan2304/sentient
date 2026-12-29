"""Camera security: journeys, over the fence, at night."""

from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.sentient.const import DOMAIN


def _t(day: int, h: int, m: int) -> datetime:
    return datetime(2026, 10, day, h, m, tzinfo=dt_util.get_default_time_zone())


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    for s, name in (("gate_person", "Gate Person occupancy"), ("garden_person", "Garden Person occupancy"),
                    ("shed_person", "Shed Person occupancy")):
        hass.states.async_set(f"binary_sensor.{s}", "off", {"friendly_name": name})
    hass.states.async_set("binary_sensor.back_gate", "off", {"device_class": "door"})
    hass.states.async_set("assist_satellite.bedroom", "idle", {"supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        "persona": "Nova", "speakers": ["assist_satellite.bedroom"], "default_speaker": "assist_satellite.bedroom",
        "quiet_start": "21:00:00", "quiet_end": "07:00:00", "camera_security": True,
        "camera_security_sensors": ["binary_sensor.gate_person", "binary_sensor.garden_person", "binary_sensor.shed_person"],
        "camera_security_inside": ["binary_sensor.garden_person", "binary_sensor.shed_person"],
        "camera_security_entries": ["binary_sensor.back_gate"], "camera_security_describe": False,
        "night_watch_announce": True, "inside_sensors": [],
    })
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _see(hass, sensor, on=True):
    name = sensor.split("_")[0].title() + " Person occupancy"
    hass.states.async_set(f"binary_sensor.{sensor}", "on" if on else "off", {"friendly_name": name})
    await hass.async_block_till_done()


async def test_daytime_journey_through_the_gate_is_logged_not_alerted(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 14, 0)))
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _see(hass, "gate_person")
    hass.states.async_set("binary_sensor.back_gate", "on", {"device_class": "door"})
    freezer.tick(timedelta(seconds=40))
    await _see(hass, "gate_person", False)
    await _see(hass, "garden_person")
    freezer.tick(timedelta(minutes=1))
    await _see(hass, "shed_person")
    freezer.tick(timedelta(minutes=4))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    items = list(entry.runtime_data.timeline.items)
    assert any(i["text"] == "Possible route: Gate → Garden → Shed" for i in items)
    assert not any(i.get("alert") for i in items) and not said


async def test_daytime_pottering_is_not_logged_and_long_trips_are_short(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 14, 0)))
    entry = await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("binary_sensor.back_gate", "on", {"device_class": "door"})
    # garden → shed → garden → shed…: someone pottering about inside, not news in the day
    for _ in range(3):
        await _see(hass, "garden_person")
        await _see(hass, "garden_person", False)
        await _see(hass, "shed_person")
        await _see(hass, "shed_person", False)
        freezer.tick(timedelta(seconds=30))
    freezer.tick(timedelta(minutes=4))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not any(i["text"].startswith("Possible route:") for i in entry.runtime_data.timeline.items)
    # in from the gate, back and forth a lot: one short line, each place once
    for s in ("gate_person", "garden_person", "shed_person", "garden_person", "shed_person", "gate_person"):
        await _see(hass, s)
        await _see(hass, s, False)
        freezer.tick(timedelta(seconds=20))
    freezer.tick(timedelta(minutes=4))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    walked = [i["text"] for i in entry.runtime_data.timeline.items if i["text"].startswith("Possible route:")]
    assert walked == ["Possible route: Gate → Garden → Shed"]


async def test_in_the_garden_without_the_gate_opening_is_an_alert(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 14, 0)))
    entry = await _setup(hass)
    freezer.tick(timedelta(minutes=20))
    await _see(hass, "garden_person")
    alerts = [i for i in entry.runtime_data.timeline.items if i.get("alert")]
    assert alerts and alerts[0]["text"].startswith("A person was reported in the garden, with no recent entry opening recorded")


async def test_anyone_at_night_with_nobody_up_is_said(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 2, 0)))
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _see(hass, "gate_person")
    assert said and said[0].data["message"].startswith("Heads up: a person was reported by the gate, with no recent indoor activity detected")


async def test_empty_later_snapshot_preserves_sensor_alert(hass: HomeAssistant, freezer) -> None:
    from unittest.mock import patch

    freezer.move_to(dt_util.as_utc(_t(21, 23, 30)))
    entry = await _setup(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.data, "camera_security_describe": True})
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    said = async_mock_service(hass, "assist_satellite", "announce")
    sec = entry.runtime_data.camsec
    replies = iter([{"data": {"person": False}}, {"data": {"person": True, "description": "A man is at the shed door."}}])

    async def fake(_hass, _data):
        return next(replies)

    updates = []
    entry.runtime_data.notifier.follow_up = lambda item, line: updates.append((item.get("text"), line))
    with patch("custom_components.sentient.camsecurity.async_generate", fake), \
            patch("custom_components.sentient.camsecurity.camera_for", lambda *_: "camera.shed"):
        await sec._async_alert("binary_sensor.shed_person", "Someone is in the shed")
        assert said and any(i.get("alert") for i in entry.runtime_data.timeline.items)
        # the phone alert is told what the picture showed, never withdrawn
        detail = "No person was visible in the later snapshot; the earlier sensor detection is unverified."
        assert updates and updates[0][1] == f"Checked the picture: {detail}"
        assert detail in [i.get("analysis") for i in entry.runtime_data.timeline.items]
        assert "No person was visible" not in said[-1].data["message"]
        await sec._async_alert("binary_sensor.shed_person", "Someone is in the shed")
    assert len(said) == 1
    assert any(i.get("analysis") == "A man is at the shed door." for i in entry.runtime_data.timeline.items)
    assert updates[-1][1] == "Checked the picture: A man is at the shed door."


async def test_in_the_garden_while_everyone_is_out_is_an_alert_by_day(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 14, 0)))
    entry = await _setup(hass)
    away = entry.runtime_data.away
    away.everyone_away = lambda: True
    away.away_since = dt_util.utcnow() - timedelta(minutes=30)
    hass.states.async_set("binary_sensor.back_gate", "on", {"device_class": "door"})
    hass.states.async_set("binary_sensor.back_gate", "off", {"device_class": "door"})  # a way in was used: not "over the fence"
    freezer.tick(timedelta(minutes=1))
    await _see(hass, "garden_person")
    alerts = [i for i in entry.runtime_data.timeline.items if i.get("alert")]
    assert alerts and alerts[0]["text"].startswith("A person was reported in the garden while everyone is out")


async def test_someone_who_has_just_left_is_not_an_away_alert(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 14, 0)))
    entry = await _setup(hass)
    away = entry.runtime_data.away
    away.everyone_away = lambda: True
    away.away_since = dt_util.utcnow() - timedelta(minutes=1)
    hass.states.async_set("binary_sensor.back_gate", "on", {"device_class": "door"})
    hass.states.async_set("binary_sensor.back_gate", "off", {"device_class": "door"})
    freezer.tick(timedelta(minutes=1))
    await _see(hass, "garden_person")
    assert not [i for i in entry.runtime_data.timeline.items if i.get("alert")]


# --- the 3D house layout says what each camera covers (sightlines.py) -------------------------------------------------

def _plan() -> dict:
    """A house with a front yard, and a back garden behind a gate: one camera at the front, two at the back."""
    return {
        "floors": [{"id": "g", "name": "Ground"}],
        "rooms": [{"id": "in", "name": "House", "f": 0, "r": [0, 0, 6, 6], "kind": "plain"},
                  {"id": "front", "name": "Front yard", "f": 0, "r": [0, -4, 6, 0], "kind": "garden", "out": 1},
                  {"id": "back", "name": "Garden", "f": 0, "r": [0, 6, 6, 26], "kind": "garden", "out": 1}],
        "openings": [
            {"id": "o1", "name": "Front door", "room": "in", "side": "N", "at": .5, "w": 1, "door": 1, "sensor": "binary_sensor.front_door"},
            {"id": "o3", "name": "Back gate", "room": "back", "side": "S", "at": .5, "w": 1, "door": 1, "sensor": "binary_sensor.back_gate"}],
        "stairs": [], "items": [],
        "places": {"camera.gate": {"room": "front", "p": [.5, .98], "aim": 0, "h": 2, "wide": 100, "far": 3.5},
                   "camera.garden": {"room": "back", "p": [.5, .01], "aim": 180, "h": 2, "wide": 80, "far": 6},
                   "camera.shed": {"room": "back", "p": [.5, .5], "aim": 180, "h": 2, "wide": 24, "far": 11}},
    }


async def _with_layout(hass: HomeAssistant, **options) -> MockConfigEntry:
    for name in ("gate", "garden", "shed"):
        hass.states.async_set(f"camera.{name}", "idle", {"friendly_name": name.title()})
    hass.states.async_set("binary_sensor.front_door", "off", {"device_class": "door", "friendly_name": "Front door"})
    entry = await _setup(hass)
    hass.config_entries.async_update_entry(entry, data={
        **entry.data, "camera_security_entries": ["binary_sensor.back_gate", "binary_sensor.front_door"], "security_reasoning": True,
        "sentient_dashboard": True, "sentient_dashboard_house": True, "sentient_dashboard_house_plan": _plan(), **options})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_two_people_on_two_sides_of_the_house_are_not_one_route(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 22, 30)))
    entry = await _with_layout(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    freezer.tick(timedelta(minutes=20))
    for sensor in ("garden_person", "gate_person", "shed_person"):  # "gate" is the camera at the front in this layout
        await _see(hass, sensor)
        await _see(hass, sensor, False)
        freezer.tick(timedelta(seconds=20))
    freezer.tick(timedelta(minutes=4))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    routes = [i for i in entry.runtime_data.timeline.items if i["text"].startswith("Possible route:")]
    assert [i["text"] for i in routes] == ["Possible route: Garden → Shed"]
    assert [stop["camera"] for stop in routes[0]["stops"]] == ["camera.garden", "camera.shed"]


async def test_going_out_by_the_gate_in_the_day_is_a_route_too(hass: HomeAssistant, freezer) -> None:
    """Seen in a real house: out by the back door and the gate, and in again a minute later. Nothing was logged, so the story of
    the day had no way to draw and stood a figure at each of the three cameras."""
    freezer.move_to(dt_util.as_utc(_t(21, 9, 0)))
    plan = _plan()
    plan["places"] |= {"camera.gate": {"room": "back", "p": [.5, .95], "aim": 180, "h": 2, "wide": 90, "far": 9}}  # it watches the street
    entry = await _with_layout(hass, sentient_dashboard_house_plan=plan)
    async_mock_service(hass, "assist_satellite", "announce")

    async def routes(*seen: str) -> list[dict]:
        """What is logged when these are seen, two seconds apart: a camera, "open" and "shut" for the gate, or "later"."""
        entry.runtime_data.camsec.clear()
        entry.runtime_data.timeline.items.clear()
        for what in seen:
            freezer.tick(timedelta(seconds=2))
            if what in ("open", "shut"):
                hass.states.async_set("binary_sensor.back_gate", "on" if what == "open" else "off", {"device_class": "door", "friendly_name": "Back gate"})
            elif what == "later":
                freezer.tick(timedelta(minutes=20))
            else:
                await _see(hass, f"{what}_person")
                await _see(hass, f"{what}_person", False)
        freezer.tick(timedelta(minutes=4))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        return [i for i in entry.runtime_data.timeline.items if i["text"].startswith("Possible route:")]

    [out] = await routes("garden", "shed", "open", "gate", "gate", "shed", "shut", "garden")
    assert out["text"] == "Possible route: Garden → Shed → Gate" and out["outward"]
    assert [stop["camera"] for stop in out["stops"]] == ["camera.garden", "camera.shed", "camera.gate"]
    [came] = await routes("gate", "open", "shed", "garden", "shut")
    assert came["text"] == "Possible route: Gate → Shed → Garden" and "outward" not in came
    assert not await routes("garden", "shed", "garden", "open", "shut"), "in the garden all along"
    assert not await routes("later", "garden", "shed", "gate"), "the gate stayed shut: that was somebody passing in the street"
    assert not await routes("open", "later", "garden", "shed", "gate"), "nor does a gate that was left open say who went through it"
    assert not await routes("shut", "shed", "open", "garden", "gate"), "away from the gate, and then somebody in the street"
    assert not await routes("shed", "gate", "open", "garden", "shut"), "inside again after that: it isn't clear who went where"
    assert not any(i.get("alert") for i in entry.runtime_data.timeline.items)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "sentient_dashboard_house": False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert not await routes("garden", "shed", "open", "gate", "shut"), "without the layout nothing says which way the gate leads"


async def test_the_front_door_does_not_explain_somebody_in_a_shut_garden(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 22, 30)))
    entry = await _with_layout(hass)
    security = entry.runtime_data.camsec
    freezer.tick(timedelta(minutes=20))
    hass.states.async_set("binary_sensor.front_door", "on", {"device_class": "door", "friendly_name": "Front door"})
    freezer.tick(timedelta(seconds=30))
    weighed = security._weigh(entry.runtime_data, "binary_sensor.shed_person", "camera.shed", "night", dt_util.utcnow())
    assert weighed["announce"] and "entry_elsewhere" in weighed["reasons"]
    assert "Front door opened too, but doesn't lead there" in weighed["explanation"]
    assert not security._weigh(entry.runtime_data, "binary_sensor.gate_person", "camera.gate", "night", dt_util.utcnow())["announce"]
    await _see(hass, "garden_person")
    texts = [i["text"] for i in entry.runtime_data.timeline.items]
    assert any("no door or gate that leads there had opened" in text for text in texts), texts
    assert "covers: Garden and Back gate" in security._covers("camera.shed")

    hass.config_entries.async_update_entry(entry, data={**entry.data, "sentient_dashboard_house_paths": False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    security = entry.runtime_data.camsec
    assert not security._weigh(entry.runtime_data, "binary_sensor.shed_person", "camera.shed", "night", dt_util.utcnow())["announce"]
    assert security._covers("camera.shed") == ""
