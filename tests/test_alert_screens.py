"""A restart in the middle of a door alert left both wall tablets on the alert page, black, until somebody reset them.

The house's script opens the alert page and waits to put the tablets back; a restart ends that wait. Sentient notes which
page the alert opened and finishes the job when it starts.
"""

from datetime import timedelta

import pytest
import voluptuous as vol
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.sentient import alert_screens
from custom_components.sentient.const import DOMAIN

HALL, LANDING = "ks_hall_tablet_notification", "ks_landing_notification"
KEY = "sentient.brain.alert_screens"


@pytest.fixture(autouse=True)
def _clock(freezer):
    return freezer


class Tablet:
    """A Kiosk Satellite tablet as ESPHome registers it. Its entity ids say nothing about what they are."""

    def __init__(self, hass: HomeAssistant, service: str, mac: str, old_ids: bool = False, controls: bool = True) -> None:
        self.hass = hass
        entry = MockConfigEntry(domain="esphome", title=service, data={
            "device_name": service.removesuffix("_notification").replace("_", "-")})
        entry.add_to_hass(hass)
        self.ids = {}
        names = {"page": ("select", "Dashboard view"), "default": ("select", "Default dashboard"), "hold": ("switch", "Hold mode")}
        for key, (domain, name) in names.items():
            if not controls and key != "page":
                continue
            unique = f"{mac}-{domain}-{name.lower().replace(' ', '_')}" if old_ids else f"{mac}/0/{domain}/{name}"
            self.ids[key] = er.async_get(hass).async_get_or_create(
                domain, "esphome", unique, suggested_object_id=f"{mac[-2:]}_{key}", config_entry=entry).entity_id

    def is_on(self, page: str, default: str = "main/home", hold: str = "off") -> None:
        for key, value in {"default": default, "hold": hold, "page": page}.items():
            if key in self.ids:
                self.hass.states.async_set(self.ids[key], value)

    def opens(self, page: str) -> None:
        self.hass.states.async_set(self.ids["page"], page)

    @property
    def page(self) -> str:
        return self.hass.states.get(self.ids["page"]).state


def _selects(hass: HomeAssistant, deaf: tuple[str, ...] = ()) -> list[tuple[str, str]]:
    asked: list[tuple[str, str]] = []

    async def select(call: ServiceCall) -> None:
        for entity_id in call.data["entity_id"] if isinstance(call.data["entity_id"], list) else [call.data["entity_id"]]:
            asked.append((entity_id, call.data["option"]))
            if entity_id not in deaf:
                hass.states.async_set(entity_id, call.data["option"])

    hass.services.async_register("select", "select_option", select, schema=vol.Schema({}, extra=vol.ALLOW_EXTRA))
    return asked


async def _sentient(hass: HomeAssistant, **options) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Sentient", data={}, options=options, entry_id="brain")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _alert(hass: HomeAssistant, *tablets: str, seconds: int = 32) -> None:
    await hass.services.async_call(DOMAIN, "reserve_tablet_camera", {
        "tablets": [f"esphome.{name}" for name in tablets], "seconds": seconds}, blocking=True)


async def _wait(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _cut_short(storage, page: str | None = "cams/alert", left: int = -60, *names: str) -> None:
    """What a restart leaves on disk."""
    until = (dt_util.utcnow() + timedelta(seconds=left)).isoformat()
    storage[KEY] = {"version": 1, "minor_version": 1, "key": KEY, "data": {"tablets": {
        name: {"until": until, "before": "main/lights", "page": page} for name in names or (HALL,)}}}


async def _finish_starting(hass: HomeAssistant) -> None:
    hass.set_state(CoreState.starting)
    hass.bus.async_fire("homeassistant_start")
    hass.set_state(CoreState.running)
    hass.bus.async_fire("homeassistant_started")
    await hass.async_block_till_done()


async def test_the_page_an_alert_opened_is_on_disk_straight_away_and_gone_when_it_ends(hass, hass_storage, freezer):
    hall, landing = Tablet(hass, HALL, "AA:01"), Tablet(hass, LANDING, "AA:02", old_ids=True)
    hall.is_on("main/home"), landing.is_on("main/lights")
    await _sentient(hass)  # tablet pop-ups are off: this doesn't depend on them
    await _alert(hass, HALL, LANDING)
    hall.opens("cams/alert"), landing.opens("cams/alert")
    await hass.async_block_till_done()
    saved = hass_storage[KEY]["data"]["tablets"]
    assert {name: note["page"] for name, note in saved.items()} == {HALL: "cams/alert", LANDING: "cams/alert"}
    hall.opens("main/home")  # the house's own script puts one back
    await hass.async_block_till_done()
    assert set(hass_storage[KEY]["data"]["tablets"]) == {LANDING}
    await _wait(hass, freezer, 43)  # nobody put this one back; that's the house's choice, not a restart
    assert hass_storage[KEY]["data"]["tablets"] == {}


async def test_a_tablet_left_on_an_alert_by_a_restart_goes_back_to_its_own_page(hass, hass_storage):
    _cut_short(hass_storage, "cams/alert", -60, HALL, LANDING)
    hall, landing = Tablet(hass, HALL, "AA:01"), Tablet(hass, LANDING, "AA:02", old_ids=True)
    asked = _selects(hass)
    hass.set_state(CoreState.not_running)
    entry = await _sentient(hass)
    hall.is_on("cams/alert")
    await hass.async_block_till_done()
    assert asked == []  # Home Assistant isn't ready to show a page yet
    await _finish_starting(hass)
    assert asked == [(hall.ids["page"], "main/home")] and hall.page == "main/home"
    landing.is_on("cams/alert", default="main/upstairs")  # this one takes longer to come back
    await hass.async_block_till_done()
    assert asked[1:] == [(landing.ids["page"], "main/upstairs")]
    assert hass_storage[KEY]["data"]["tablets"] == {}
    screens = entry.runtime_data.alert_screens
    assert {item["tablet"] for item in screens.cleared} == {HALL, LANDING}
    said = [item for item in entry.runtime_data.timeline.items if "after a restart" in item["text"]]
    assert len(said) == 2 and all(item["recovered"] for item in said)


@pytest.mark.parametrize(("page", "hold", "noted"), [
    ("main/lights", "off", "cams/alert"),  # somebody chose another page
    ("cams/alert", "on", "cams/alert"),  # held there on purpose
    ("cams/alert", "off", None),  # the alert never opened this page, so it isn't Sentient's to close
])
async def test_a_tablet_somebody_is_using_is_left_alone(hass, hass_storage, page, hold, noted):
    _cut_short(hass_storage, noted)
    hall = Tablet(hass, HALL, "AA:01")
    asked = _selects(hass)
    hass.set_state(CoreState.not_running)
    entry = await _sentient(hass)
    hall.is_on(page, hold=hold)
    await _finish_starting(hass)
    hall.opens("main/home")
    hall.opens("cams/alert")  # opened later by somebody: the note was used up
    await hass.async_block_till_done()
    assert asked == [] and entry.runtime_data.alert_screens.cleared == []
    assert hass_storage[KEY]["data"]["tablets"] == {}


async def test_an_alert_with_time_left_stays_up_until_it_is_over(hass, hass_storage, freezer):
    _cut_short(hass_storage, "cams/alert", 40)
    hall = Tablet(hass, HALL, "AA:01")
    asked = _selects(hass)
    hass.set_state(CoreState.not_running)
    await _sentient(hass)
    hall.is_on("cams/alert")
    await _finish_starting(hass)
    await _wait(hass, freezer, 30)
    assert asked == []
    await _wait(hass, freezer, 11)
    assert asked == [(hall.ids["page"], "main/home")]


async def test_a_new_alert_after_the_restart_is_not_closed_early(hass, hass_storage, freezer):
    _cut_short(hass_storage, "cams/alert", 20)
    hall = Tablet(hass, HALL, "AA:01")
    asked = _selects(hass)
    hass.set_state(CoreState.not_running)
    await _sentient(hass)
    hall.is_on("cams/alert")
    await _finish_starting(hass)
    await _alert(hass, HALL, seconds=62)  # the bell again; the page is already open, so it doesn't change
    await _wait(hass, freezer, 60)
    assert asked == [] and hass_storage[KEY]["data"]["tablets"][HALL]["page"] == "cams/alert"
    hall.opens("main/home")
    await hass.async_block_till_done()
    assert hass_storage[KEY]["data"]["tablets"] == {}


async def test_reloading_only_sentient_leaves_the_alert_to_the_house(hass, hass_storage, freezer):
    hall = Tablet(hass, HALL, "AA:01")
    hall.is_on("main/home")
    asked = _selects(hass)
    entry = await _sentient(hass)
    await _alert(hass, HALL)
    hall.opens("cams/alert")
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await _wait(hass, freezer, 20)
    assert asked == [] and set(hass_storage[KEY]["data"]["tablets"]) == {HALL}  # a restart now is still covered
    await _wait(hass, freezer, 30)
    assert asked == [] and hass_storage[KEY]["data"]["tablets"] == {}


async def test_an_alert_that_runs_out_while_home_assistant_is_stopping_is_kept(hass, hass_storage, freezer):
    hall = Tablet(hass, HALL, "AA:01")
    hall.is_on("main/home")
    entry = await _sentient(hass)
    hass.set_state(CoreState.stopping)  # the bell rings during the shutdown, which can take over a minute
    await _alert(hass, HALL)
    hall.opens("cams/alert")
    await hass.async_block_till_done()
    await _wait(hass, freezer, 50)
    assert entry.runtime_data.alert_screens._notes[HALL]["page"] == "cams/alert"
    hass.bus.async_fire("homeassistant_final_write")
    await hass.async_block_till_done()
    assert hass_storage[KEY]["data"]["tablets"][HALL]["page"] == "cams/alert"
    hass.set_state(CoreState.running)


async def test_a_page_somebody_opens_during_an_alert_is_theirs(hass, hass_storage, freezer):
    hall = Tablet(hass, HALL, "AA:01")
    hall.is_on("main/home")
    await _sentient(hass)
    await _alert(hass, HALL)
    hall.opens("cams/alert")
    await _wait(hass, freezer, 5)
    hall.opens("main/lights")
    await hass.async_block_till_done()
    assert hass_storage[KEY]["data"]["tablets"] == {}
    await _alert(hass, HALL)
    await _wait(hass, freezer, 15)  # the alert didn't open a page; a move this late is somebody's
    hall.opens("main/heating")
    await hass.async_block_till_done()
    assert hass_storage[KEY]["data"]["tablets"] == {}


async def test_a_tablet_that_does_not_answer_is_asked_three_times(hass, hass_storage, freezer, caplog):
    _cut_short(hass_storage)
    hall = Tablet(hass, HALL, "AA:01")
    asked = _selects(hass, deaf=(hall.ids["page"],))
    hass.set_state(CoreState.not_running)
    await _sentient(hass)
    hall.is_on("cams/alert")
    await _finish_starting(hass)
    for _ in range(5):
        await _wait(hass, freezer, 21)
    assert len(asked) == 3 and "couldn't take" in caplog.text
    assert hass_storage[KEY]["data"]["tablets"] == {}


async def test_the_page_before_the_alert_is_used_when_the_tablet_has_no_default(hass, hass_storage):
    _cut_short(hass_storage)
    hall = Tablet(hass, HALL, "AA:01", controls=False)
    asked = _selects(hass)
    hass.set_state(CoreState.not_running)
    await _sentient(hass)
    hall.is_on("cams/alert")
    await _finish_starting(hass)
    assert asked == [(hall.ids["page"], "main/lights")]


async def test_a_tablet_that_never_comes_back_is_forgotten(hass, hass_storage, freezer):
    _cut_short(hass_storage)
    hall = Tablet(hass, HALL, "AA:01")
    asked = _selects(hass)
    hass.set_state(CoreState.not_running)
    await _sentient(hass)
    await _finish_starting(hass)
    await _wait(hass, freezer, alert_screens.GIVE_UP + 1)
    hall.is_on("cams/alert")
    await hass.async_block_till_done()
    assert asked == [] and hass_storage[KEY]["data"]["tablets"] == {}


async def test_switched_off_it_keeps_nothing_and_moves_nothing(hass, hass_storage):
    _cut_short(hass_storage)
    hall = Tablet(hass, HALL, "AA:01")
    asked = _selects(hass)
    hass.set_state(CoreState.not_running)
    entry = await _sentient(hass, clear_stuck_alerts=False)
    hall.is_on("cams/alert")
    await _finish_starting(hass)
    assert asked == [] and KEY not in hass_storage
    hall.opens("main/home")
    await _alert(hass, HALL)
    hall.opens("cams/alert")
    await hass.async_block_till_done()
    assert KEY not in hass_storage
    hass.config_entries.async_update_entry(entry, options={"clear_stuck_alerts": True})
    await hass.async_block_till_done()
    hall.opens("main/home")
    await _alert(hass, HALL)
    hall.opens("cams/alert")
    await hass.async_block_till_done()
    assert HALL in hass_storage[KEY]["data"]["tablets"]
    hass.config_entries.async_update_entry(entry, options={"clear_stuck_alerts": False})  # in the middle of an alert
    await hass.async_block_till_done()
    assert KEY not in hass_storage


async def test_other_esphome_devices_are_ignored(hass, hass_storage):
    await _sentient(hass)
    await _alert(hass, "plain_node_notification")
    assert KEY not in hass_storage or hass_storage[KEY]["data"]["tablets"] == {}


@pytest.mark.parametrize("during", ["hold", "other_page", "new_alert", "unload", "disable"])
async def test_a_queued_recovery_rechecks_the_tablet_before_moving_it(hass, hass_storage, during):
    _cut_short(hass_storage)
    hall = Tablet(hass, HALL, "AA:01")
    asked = _selects(hass)
    hass.set_state(CoreState.not_running)
    screens = (await _sentient(hass)).runtime_data.alert_screens
    await _finish_starting(hass)
    hall.is_on("cams/alert")
    screens._try(HALL)  # queues the select call for the next event-loop turn
    assert HALL in screens._asking
    if during == "hold":
        hall.is_on("cams/alert", hold="on")
    elif during == "other_page":
        hall.opens("main/music")
    elif during == "new_alert":
        await screens.async_reserved([HALL], 45)
    elif during == "unload":
        screens.async_stop()
    else:
        await screens.async_configure({alert_screens.CONF_CLEAR_ALERTS: False})
    await hass.async_block_till_done()
    assert not asked and not screens.cleared
    assert hall.page == ("main/music" if during == "other_page" else "cams/alert")
