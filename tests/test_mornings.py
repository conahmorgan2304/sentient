"""Mornings that follow the phones' alarms: the heating's warm-by time, the late-morning note, a lie-in, the House
sensor's next alarm for the dashboard, and nothing at all when switched off; and what someone
chose to happen when the alarm rings."""

from datetime import datetime, timedelta
from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.innerlife import InnerLife, day_note
from custom_components.sentient.mornings import Mornings

PHONE = "sensor.pixel_next_alarm"
OPTIONS = {"persona": "Nova", "quiet_start": "00:00:00", "quiet_end": "00:00:00", "voice_agent": "conversation.ai"}


def _alarm(hass: HomeAssistant, when: datetime | None, entity_id: str = PHONE) -> None:
    hass.states.async_set(entity_id, when.astimezone(dt_util.UTC).isoformat() if when else "unavailable",
                          {"device_class": "timestamp"})


def _at(day_offset: int, hour: int, minute: int = 0) -> datetime:
    return (dt_util.now() + timedelta(days=day_offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_heating_is_warm_by_the_alarm_and_remembers_it_after_it_rings(hass: HomeAssistant, freezer) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-21T05:00:00+00:00")
    _alarm(hass, _at(0, 7))
    entry = await _setup(hass, morning_alarms=True, warm_by_weekdays="06:30")
    rt = entry.runtime_data
    today = dt_util.now()
    assert rt.heating.wake_minute(today) == 7 * 60  # the alarm beats the usual time for that morning
    assert rt.heating.wake_minute(today + timedelta(days=1)) == 6 * 60 + 30  # no alarm seen for tomorrow yet

    freezer.move_to("2026-12-21T07:01:00+00:00")
    _alarm(hass, _at(1, 6, 45))  # it rang: the phone moves on to tomorrow's
    await hass.async_block_till_done()
    assert rt.mornings.alarm_minute(dt_util.now()) == 7 * 60  # this morning's alarm is still known
    assert rt.heating.wake_minute(dt_util.now() + timedelta(days=1)) == 6 * 60 + 45
    plan = rt.heating.plan("climate.none", dt_util.now())
    assert plan["warm_by"] == "06:45"

    _alarm(hass, _at(1, 14, 30))  # tomorrow's 06:45 was switched off, and an afternoon nap alarm isn't a getting-up time
    await hass.async_block_till_done()
    assert rt.mornings.alarm_minute(dt_util.now() + timedelta(days=1)) is None
    assert rt.heating.wake_minute(dt_util.now() + timedelta(days=1)) == 6 * 60 + 30
    assert rt.mornings.alarm_minute(dt_util.now()) == 7 * 60  # this morning's, which rang, is kept


async def test_off_changes_nothing(hass: HomeAssistant, freezer) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-21T05:00:00+00:00")
    _alarm(hass, _at(0, 7))
    entry = await _setup(hass, warm_by_weekdays="06:30")
    rt = entry.runtime_data
    assert "mornings" in rt.dormant
    assert rt.heating.wake_minute(dt_util.now()) == 6 * 60 + 30
    assert rt.mornings.lie_in(dt_util.now()) is False and rt.mornings.next_alarm() is None
    house = hass.states.get("sensor.nova_house")
    assert house is not None and "next_alarm" not in house.attributes

    hass.config_entries.async_update_entry(entry, options={**entry.data, "morning_alarms": True, "preheat": True})
    await hass.async_block_till_done()
    assert "mornings" not in rt.dormant and rt.heating.wake_minute(dt_util.now()) == 7 * 60
    house = hass.states.get("sensor.nova_house")
    assert house.attributes["next_alarm"] == _at(0, 7).isoformat() and house.attributes["warm_by_alarm"] is True
    _alarm(hass, _at(1, 6, 15))  # the House sensor follows the phone, for the dashboard
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nova_house").attributes["next_alarm"] == _at(1, 6, 15).isoformat()


class _Timeline:
    def __init__(self) -> None:
        self.items = []

    def add(self, kind, text, detail=None, **kw):
        self.items.append((kind, text, detail))


async def test_late_note_waits_for_the_alarm_and_a_lie_in_isnt_late(hass: HomeAssistant, freezer) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-21T05:00:00+00:00")
    _alarm(hass, _at(0, 7))
    mornings = Mornings(hass, {"morning_alarms": True})
    await mornings.async_start()
    rt = SimpleNamespace(
        sleep=SimpleNamespace(enabled=True, asleep=True), heating=SimpleNamespace(wake_minute=lambda d: 6 * 60 + 4),
        away=SimpleNamespace(everyone_away=lambda: False), holiday=SimpleNamespace(active=False),
        timeline=_Timeline(), mornings=mornings, memory=None, learner=None)
    inner = InnerLife(hass, "t", {}, lambda: rt)

    freezer.move_to("2026-12-21T07:34:00+00:00")  # late for the learned 06:04, but not for a 07:00 alarm
    _alarm(hass, _at(1, 7))  # the alarm rang and moved on
    assert not inner.check_day(dt_util.now()) and not inner.thoughts
    freezer.move_to("2026-12-21T08:31:00+00:00")
    assert inner.check_day(dt_util.now())
    late = inner.thoughts[0]
    assert late["text"] == "Nobody's up yet, and the alarm was set for 07:00. I'm leaving everyone be, but noting it."
    assert day_note(late, asleep=False) == "This morning nobody was up yet at 08:31, though the alarm was set for 07:00."
    assert rt.timeline.items[-1] == ("mind", "Later than usual: nobody's up yet", "alarm set for 07:00")

    freezer.move_to("2026-12-22T05:00:00+00:00")
    _alarm(hass, _at(1, 7))  # no alarm this morning: tomorrow's is next
    freezer.move_to("2026-12-22T09:00:00+00:00")
    assert mornings.lie_in(dt_util.now())
    assert not inner.check_day(dt_util.now())
    _alarm(hass, None)  # the phone isn't reporting: not known to be a lie-in, so the usual time applies
    assert not mornings.lie_in(dt_util.now())
    assert inner.check_day(dt_util.now())
    mornings.async_stop()


# ----- what happens when it rings ----------------------------------------------------------
KETTLE = {"action": "switch.turn_on", "target": {"entity_id": "switch.kettle"}}
RING = {"morning_alarms": True, "alarm_sensors": [PHONE], "alarm_ring": True, "alarm_actions": [KETTLE]}


async def _ring_house(hass: HomeAssistant, freezer, at: str = "2026-12-21T05:00:00+00:00", **extra):
    """A house with an alarm at 07:00 and a kettle: the entry, its runtime and the kettle's calls."""
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(at)
    hass.states.async_set("switch.kettle", "off", {"friendly_name": "Kettle"})
    _alarm(hass, _at(0, 7))
    entry = await _setup(hass, **{**RING, **extra})
    return entry, entry.runtime_data, async_mock_service(hass, "switch", "turn_on")  # after setup, which adds the real one


async def _go(hass: HomeAssistant, freezer, at: str) -> None:
    freezer.move_to(at)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


def _said(rt) -> list[str]:
    return [e["text"] for e in rt.timeline.since(hours=1) if "morning alarm" in e["text"].lower()]


async def test_the_alarm_puts_the_kettle_on_once_and_a_snooze_does_not(hass: HomeAssistant, freezer) -> None:
    _, rt, calls = await _ring_house(hass, freezer)
    await _go(hass, freezer, "2026-12-21T06:59:50+00:00")
    assert not calls
    await _go(hass, freezer, "2026-12-21T06:59:56+00:00")
    assert [c.data["entity_id"] for c in calls] == [["switch.kettle"]]
    assert _said(rt) == ["Home Assistant accepted the morning alarm actions. Device changes were not checked"]

    _alarm(hass, _at(0, 7, 5))  # snoozed
    await hass.async_block_till_done()
    await _go(hass, freezer, "2026-12-21T07:05:01+00:00")
    assert len(calls) == 1
    _alarm(hass, _at(1, 6, 45))  # and tomorrow it works again
    await hass.async_block_till_done()
    await _go(hass, freezer, "2026-12-22T06:45:01+00:00")
    assert len(calls) == 2


async def test_a_restart_during_the_snooze_does_not_do_it_twice(hass: HomeAssistant, freezer) -> None:
    entry, _, calls = await _ring_house(hass, freezer)
    await _go(hass, freezer, "2026-12-21T07:00:00+00:00")
    assert len(calls) == 1
    _alarm(hass, _at(0, 7, 10))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await _go(hass, freezer, "2026-12-21T07:10:01+00:00")
    assert len(calls) == 1


async def test_an_alarm_moved_or_switched_off_takes_the_kettle_with_it(hass: HomeAssistant, freezer) -> None:
    _, _, calls = await _ring_house(hass, freezer)
    _alarm(hass, _at(0, 8))
    await hass.async_block_till_done()
    await _go(hass, freezer, "2026-12-21T07:00:30+00:00")
    assert not calls
    _alarm(hass, None)
    await hass.async_block_till_done()
    await _go(hass, freezer, "2026-12-21T08:00:30+00:00")
    assert not calls


async def test_an_afternoon_alarm_or_the_setting_off_does_nothing(hass: HomeAssistant, freezer) -> None:
    entry, rt, calls = await _ring_house(hass, freezer, alarm_ring=False)
    await _go(hass, freezer, "2026-12-21T07:00:30+00:00")
    assert not calls and not _said(rt)
    # switched on without a restart: the next one counts, but not a nap's
    _alarm(hass, _at(0, 14, 30))
    hass.config_entries.async_update_entry(entry, options={**entry.data, "alarm_ring": True})
    await hass.async_block_till_done()
    await _go(hass, freezer, "2026-12-21T14:30:30+00:00")
    assert not calls
    _alarm(hass, _at(1, 7))
    await hass.async_block_till_done()
    await _go(hass, freezer, "2026-12-22T07:00:00+00:00")
    assert len(calls) == 1


async def test_a_phone_that_is_out_leaves_the_house_alone(hass: HomeAssistant, freezer) -> None:
    phone = MockConfigEntry(domain="mobile_app", title="Pixel")
    phone.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=phone.entry_id, identifiers={("mobile_app", "pixel")})
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "mobile_app", "next", suggested_object_id="pixel_next_alarm", device_id=device.id)
    registry.async_get_or_create("device_tracker", "mobile_app", "where", suggested_object_id="pixel", device_id=device.id)
    hass.states.async_set("device_tracker.pixel", "not_home")
    _, rt, calls = await _ring_house(hass, freezer)
    await _go(hass, freezer, "2026-12-21T07:00:00+00:00")
    assert not calls
    assert _said(rt) == ["The morning alarm rang, but its phone isn't at home, so nothing was switched on"]

    hass.states.async_set("device_tracker.pixel", "home")
    _alarm(hass, _at(0, 7, 30))  # back home before a later alarm the same morning
    await hass.async_block_till_done()
    await _go(hass, freezer, "2026-12-21T07:30:00+00:00")
    assert len(calls) == 1


async def test_it_says_when_the_kettle_was_offline_or_never_to_be_touched(hass: HomeAssistant, freezer) -> None:
    entry, rt, calls = await _ring_house(hass, freezer)
    hass.states.async_set("switch.kettle", "unavailable", {"friendly_name": "Kettle"})
    await _go(hass, freezer, "2026-12-21T07:00:00+00:00")
    assert _said(rt) == ["Something you set for the morning alarm was offline"]

    hass.config_entries.async_update_entry(entry, options={**entry.data, "never_entities": ["switch.kettle"]})
    _alarm(hass, _at(1, 7))
    await hass.async_block_till_done()
    before = len(calls)
    await _go(hass, freezer, "2026-12-22T07:00:00+00:00")
    assert len(calls) == before
    assert _said(rt) == ["What you set for the morning alarm didn't run"]


async def test_alarm_cancelled_during_save_does_not_start_actions(hass: HomeAssistant, freezer, monkeypatch):
    _, rt, calls = await _ring_house(hass, freezer)
    morning = rt.mornings

    async def disable(_data):
        morning.options = {**morning.options, "alarm_ring": False}

    monkeypatch.setattr(morning._store, "async_save", disable)
    await _go(hass, freezer, "2026-12-21T06:59:56+00:00")
    assert not calls and not _said(rt)


async def test_alarm_moved_during_save_can_still_run_at_the_new_time(hass, freezer, monkeypatch):
    _, rt, calls = await _ring_house(hass, freezer)
    morning = rt.mornings
    save = morning._store.async_save

    async def move(data):
        await save(data)
        monkeypatch.setattr(morning._store, "async_save", save)
        _alarm(hass, _at(0, 8))

    monkeypatch.setattr(morning._store, "async_save", move)
    await _go(hass, freezer, "2026-12-21T06:59:56+00:00")
    assert not calls
    await _go(hass, freezer, "2026-12-21T07:59:56+00:00")
    assert len(calls) == 1


async def test_alarm_actions_stop_when_unloaded_during_validation(hass, freezer, monkeypatch):
    _, rt, calls = await _ring_house(hass, freezer)
    from custom_components.sentient import shortcuts

    validate = shortcuts.async_validate_actions_config

    async def stop(*args):
        sequence = await validate(*args)
        rt.mornings.async_stop()
        return sequence

    monkeypatch.setattr(shortcuts, "async_validate_actions_config", stop)
    await _go(hass, freezer, "2026-12-21T06:59:56+00:00")
    assert not calls


async def test_alarm_completion_requires_the_device_to_report_its_new_state(hass, freezer):
    _, rt, _ = await _ring_house(hass, freezer)

    async def kettle(call):
        hass.states.async_set("switch.kettle", "on", context=call.context)

    hass.services.async_register("switch", "turn_on", kettle)
    await _go(hass, freezer, "2026-12-21T06:59:56+00:00")
    assert _said(rt) == ["The morning alarm rang, so what you set for it was done"]
