"""Mornings that follow the phones' alarms: the heating's warm-by time, the late-morning note, a lie-in, the House
sensor's next alarm for the dashboard, and nothing at all when switched off."""

from datetime import datetime, timedelta
from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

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
