"""Somebody hanging about: the whole visit added up from Frigate's short events, and weighed once by plain rules."""
from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message, async_fire_time_changed

from custom_components.sentient.camsecurity import CameraSecurity
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.lingering import CONF_LINGERING, CONF_LINGERING_MINUTES, minutes
from custom_components.sentient.security_events import CONF_HIDDEN_ZONES, SecurityEvents

WEEK = json.loads((Path(__file__).parent / "fixtures" / "lingering" / "week.json").read_text(encoding="utf-8"))["visits"]
DOORS = {"front_door": "Front door", "back_door": "Back door", "back_gate": "Back gate"}
CAMERAS = ("drive", "yard", "garden", "bell", "porch")
OPTIONS = {
    "camera_security": True, CONF_LINGERING: True, "security_event_evidence": True, "security_incidents": True,
    "camera_security_sensors": [f"binary_sensor.{c}_person_occupancy" for c in ("drive", "yard", "garden", "bell")],
    "camera_security_entries": [f"binary_sensor.{d}" for d in DOORS],
    "incident_front": ["camera.bell", "camera.porch", "binary_sensor.front_door"],
    CONF_HIDDEN_ZONES: ["drive/path"], "camera_security_describe": False,
}


class House:
    """The real event reader and camera security, with a stand-in for the rest of the house."""

    def __init__(self, hass: HomeAssistant, freezer, **options) -> None:
        from custom_components.sentient.incidents import Incidents

        self.hass, self.freezer, self.options = hass, freezer, {**OPTIONS, **options}
        for camera in CAMERAS:
            hass.states.async_set(f"camera.{camera}", "idle", {"friendly_name": camera.title()})
            hass.states.async_set(f"binary_sensor.{camera}_person_occupancy", "on", {"friendly_name": f"{camera.title()} Person occupancy"})
        for door, name in DOORS.items():
            hass.states.async_set(f"binary_sensor.{door}", "off", {"friendly_name": name})
        self.rows: list[dict] = []
        self.speech = SimpleNamespace(_privacy_generation=0, _guest_generation=0, guest_mode=False, quiet_hours_now=lambda: False)
        self.away = SimpleNamespace(everyone_away=lambda: False, people=lambda: [])
        self.rt = SimpleNamespace(speech=self.speech, ai=SimpleNamespace(_generation=0), away=self.away, options=self.options,
                                  night_watch=SimpleNamespace(someone_inside=lambda _now: None), watches=SimpleNamespace(spend=lambda _k: False),
                                  timeline=SimpleNamespace(add=self._add, mark=Mock()))
        self.rt.incidents = Incidents(hass, "test", self.options)
        self.rt.camsec = CameraSecurity(hass, self.options, lambda: self.rt)
        self.events = self.rt.security_events = SecurityEvents(hass, "test", self.options, lambda: self.rt)
        self.events._zoned = set(CAMERAS)
        with patch.object(self.events, "_refresh_zones"):
            self.events.configure(self.options)
        self.lingering = self.events.lingering

    def _add(self, kind, text, detail="", **more):
        self.rows.append({"kind": kind, "text": text, **more})
        return self.rows[-1]

    @property
    def alerts(self) -> list[str]:
        return [r["text"] for r in self.rows if r.get("alert")]

    async def tick(self, seconds: float = 1) -> None:
        self.freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(self.hass)
        await self.hass.async_block_till_done()

    def door(self, name: str, state: str) -> None:
        self.hass.states.async_set(f"binary_sensor.{name}", state, {"friendly_name": DOORS[name]})

    def frigate(self, camera="drive", who="1.5-a", zones=("Drive1",), path=((0.2, 0.9), (0.5, 0.6)), kind="update", **more) -> None:
        now = dt_util.utcnow().timestamp()
        after = {"id": who, "camera": camera, "label": "person", "false_positive": False, "start_time": now, "frame_time": now,
                 "end_time": now if kind == "end" else None, "entered_zones": list(zones), "current_zones": list(zones),
                 "path_data": [[list(p), now] for p in path], **more}
        self.events._message(SimpleNamespace(payload=json.dumps({"type": kind, "after": after})))

    async def stay(self, seconds: int, every: int = 60, **message) -> None:
        """Somebody is there for this long, and Frigate says so once a minute as it does."""
        for second in range(0, seconds, 5):
            if second % every == 0:
                self.frigate(kind="update" if second else "new", **message)
            await self.tick(5)
        self.frigate(kind="end", **message)
        await self.hass.async_block_till_done()


@pytest.mark.parametrize("visit", WEEK, ids=[v["name"].replace(" ", "-") for v in WEEK])
async def test_the_long_visits_of_a_real_week(hass: HomeAssistant, freezer, visit) -> None:
    house = House(hass, freezer)
    doors = sorted((at, name, state) for name, opened, shut in visit["doors"] for at, state in ((opened, "on"), (shut, "off")))
    said = []
    for n, (camera, start, length, zones, (x1, y1, x2, y2), across, down) in enumerate(visit["events"]):
        path = [[x1, y1], [min(1, x1 + across) if x1 + across <= 1 else x1 - across, y1 + down if y1 + down <= 1 else y1 - down], [x2, y2]]
        message = {"camera": camera, "who": f"{n}.5-v", "zones": zones, "path": path}
        said.append((start, n, {**message, "kind": "new", "path": path[:1]}))
        said += [(start + s, n, {**message, "kind": "update"}) for s in [2, *range(60, int(length), 60)]]
        said.append((start + length, n, {**message, "kind": "end"}))
    todo = sorted([(at, 0, i, d) for i, (at, *d) in enumerate(doors)] + [(at, 1, i, m) for i, (at, _n, m) in enumerate(sorted(said, key=lambda r: r[:2]))],
                  key=lambda r: r[:3])
    clock = min(-20, *(at for at, *_ in todo))
    while todo and clock < 1100:
        while todo and todo[0][0] <= clock:
            _at, is_message, _i, what = todo.pop(0)
            house.frigate(**what) if is_message else house.door(*what)
        await house.tick(1 if clock >= -20 else max(1, -20 - clock))
        clock = clock + 1 if clock >= -20 else -20
    await house.tick(70)
    outcomes = [r["outcome"] for r in house.lingering.recent]
    assert outcomes == ([visit["expect"]] if visit["expect"] else []), house.lingering.recent
    assert len(house.alerts) == (visit["expect"] == "alerted")


async def test_one_alert_for_a_visit_frigate_split_up(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    await house.stay(50, who="1.5-a")
    await house.tick(20)
    await house.stay(50, who="2.5-b", camera="yard", zones=("Yard",))
    assert not house.alerts, "a hundred seconds so far"
    await house.stay(200, who="3.5-c", path=((0.4, 0.5), (0.2, 0.5)))
    assert len(house.alerts) == 1 and house.alerts[0].startswith("Somebody has been hanging about at the Drive camera for about 2 minutes")
    assert house.lingering.recent[0]["cameras"] == ["camera.yard", "camera.drive"]
    await house.tick(30)
    await house.stay(300, who="4.5-d")
    assert len(house.alerts) == 1, "still the same visit"


async def test_visits_a_minute_apart_and_passers_by_never_add_up(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    for n in range(4):
        await house.stay(70, who=f"{n}.5-a")
        await house.tick(70)
    await house.stay(400, who="9.5-p", zones=("path",))
    assert not house.lingering.recent and not house.alerts
    assert house.lingering._seen.keys() <= {"back"}


async def test_the_path_ends_the_time_spent_in_the_zone(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    house.frigate(kind="new")
    await house.tick(40)
    house.frigate(current_zones=["path"], entered_zones=["Drive1", "path"])
    for _ in range(6):
        await house.tick(50)
        house.frigate(current_zones=["path"], entered_zones=["Drive1", "path"])
    assert not house.lingering.recent


async def test_something_that_never_moves_isnt_somebody_until_somebody_stops_there(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    still = {"path": ((0.91, 0.93), (0.92, 0.94))}
    await house.stay(300, who="1.5-post", **still)
    assert not house.lingering.recent
    await house.tick(90)
    await house.stay(30, who="2.5-real", path=((0.4, 0.5), (0.9, 0.9)))  # somebody walks up, then stands: Frigate starts again
    await house.stay(120, who="3.5-stood", **still)
    assert [r["outcome"] for r in house.lingering.recent] == ["alerted"]


async def test_a_lost_end_doesnt_leave_somebody_there(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    house.frigate(kind="new")
    for _ in range(12):
        await house.tick(20)
    assert not house.lingering.recent and not house.lingering._timers
    await house.stay(60, who="2.5-b")
    assert not house.alerts


async def test_a_camera_without_zones_times_each_person_alone(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    house.events._zoned.discard("garden")
    for n in range(4):
        await house.stay(50, who=f"{n}.5-g", camera="garden", zones=())
    assert not house.lingering.recent
    await house.stay(130, who="8.5-g", camera="garden", zones=())
    assert [r["outcome"] for r in house.lingering.recent] == ["alerted"]


@pytest.mark.parametrize(("doors", "outcome"), [
    ({"back_door": 10}, "household"), ({"back_gate": 10}, "alerted"), ({"front_door": 10}, "alerted"), ({"back_door": 400}, "alerted"),
])
async def test_only_a_door_into_that_side_of_the_house_explains_it(hass: HomeAssistant, freezer, doors, outcome) -> None:
    house = House(hass, freezer)
    for door, before in doors.items():
        house.door(door, "on")
        await house.tick(3)
        house.door(door, "off")
        await house.tick(before)
    await house.stay(140)
    assert [r["outcome"] for r in house.lingering.recent] == [outcome], house.lingering.recent[0]["why"]


async def test_a_door_sensor_coming_back_isnt_a_door_opening(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    house.door("back_door", "unavailable")
    await house.tick(5)
    house.door("back_door", "off")
    await house.stay(140)
    assert len(house.alerts) == 1


async def test_the_household_still_out_there_after_the_door_shut(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    house.door("back_door", "on")
    await house.tick(3)
    house.door("back_door", "off")
    await house.stay(140)
    await house.tick(240)
    await house.stay(140, who="2.5-b")
    assert [r["outcome"] for r in house.lingering.recent] == ["household", "household"]
    house.away.everyone_away = lambda: True
    await house.tick(240)
    await house.stay(140, who="3.5-c")
    assert house.lingering.recent[0]["outcome"] == "alerted", "everyone has gone out, so it isn't them"


async def test_somebody_who_has_just_come_home(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    hass.states.async_set("person.sam", "not_home", {"friendly_name": "Sam"})
    await house.tick(60)
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    await house.stay(140)
    assert house.lingering.recent[0]["outcome"] == "household" and "Sam arrived home" in house.lingering.recent[0]["why"]


async def test_off_guests_and_forgetting_stop_it_and_the_time_is_the_households(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer, **{CONF_LINGERING_MINUTES: 4})
    house.frigate(kind="new")
    await house.tick(50)
    house.speech.guest_mode = True
    house.frigate()
    assert not house.lingering._seen and not house.lingering._timers
    house.speech.guest_mode = False
    await house.stay(200)
    assert not house.lingering.recent
    await house.tick(70)
    house.frigate(kind="new", who="2.5-b")
    house.events.invalidate()  # Forget recent
    assert not house.lingering._seen and not house.lingering._timers
    await house.stay(250, who="3.5-c")
    assert len(house.alerts) == 1 and "about 4 minutes" in house.alerts[0]
    with patch.object(house.events, "_refresh_zones"):
        house.events.configure({**house.options, CONF_LINGERING: False})
    await house.stay(300, who="4.5-d")
    assert not house.lingering._seen and not house.lingering.recent and house.lingering._watch is None
    assert [minutes({CONF_LINGERING_MINUTES: v}) for v in (None, "x", 0, 99, 5)] == [2, 2, 2, 30, 5]


async def test_frigate_going_away_is_not_somebody_staying(hass: HomeAssistant, freezer) -> None:
    house = House(hass, freezer)
    for camera in CAMERAS:
        hass.states.async_set(f"binary_sensor.{camera}_person_occupancy", "unavailable")
    await house.stay(140)
    assert not house.alerts and house.lingering.recent[0]["outcome"] == "not alerted"


async def test_the_layout_says_which_door_leads_there(hass: HomeAssistant, freezer) -> None:
    """With a layout, a gate is known by where it is, whatever it is called, and a door that can't lead there explains nothing."""
    ways = [SimpleNamespace(sensor="binary_sensor.back_door", gate=True), SimpleNamespace(sensor="binary_sensor.front_door", gate=False)]
    lines = SimpleNamespace(ways=ways, explains=lambda door, camera, opened: camera == "camera.bell")
    house = House(hass, freezer)
    with patch("custom_components.sentient.lingering.sightlines", return_value=lines):
        for door in ("back_door", "front_door"):
            house.door(door, "on")
        await house.stay(140)
        assert house.lingering.recent[0]["outcome"] == "alerted"
        await house.stay(140, who="2.5-b", camera="bell", zones=("Step",))
        assert house.lingering.recent[0]["outcome"] == "household"


async def test_it_works_in_the_running_integration(hass: HomeAssistant, freezer, mqtt_mock) -> None:
    hass.states.async_set("camera.drive", "idle", {"friendly_name": "Drive"})
    hass.states.async_set("binary_sensor.drive_person_occupancy", "on", {"friendly_name": "Drive Person occupancy"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        "persona": "Nova", "speakers": [], "camera_security": True, CONF_LINGERING: True, "camera_security_describe": False,
        "camera_security_sensors": ["binary_sensor.drive_person_occupancy"],
    })
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    rt = entry.runtime_data

    async def said(kind: str, x: float) -> None:
        now = dt_util.utcnow().timestamp()
        async_fire_mqtt_message(hass, "frigate/events", json.dumps({"type": kind, "after": {
            "id": "7.5-a", "camera": "drive", "label": "person", "false_positive": False, "start_time": now, "frame_time": now, "end_time": None,
            "entered_zones": ["Drive1"], "current_zones": ["Drive1"], "path_data": [[[0.2, 0.9], now], [[x, 0.9], now]]}}))
        await hass.async_block_till_done()

    await said("new", 0.2)
    for x in (0.4, 0.5, 0.6):
        freezer.tick(timedelta(seconds=45))
        async_fire_time_changed(hass)
        await said("update", x)
    alerts = [i for i in rt.timeline.items if i.get("alert")]
    assert len(alerts) == 1 and "hanging about at the Drive camera" in alerts[0]["text"]
    assert rt.camsec.describe()["hanging_about"]["recent"][0]["outcome"] == "alerted"
