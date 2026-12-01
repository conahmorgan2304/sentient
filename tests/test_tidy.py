"""Tidy checks: zones looked at when the room goes quiet, at set times or by voice; reminders until tidy."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.sentient.items import Items
from custom_components.sentient.kinds import KINDS
from custom_components.sentient.tidy import MAX_REMINDERS, TidyChecks, check_times, matches

GEN = "custom_components.sentient.tidy.async_generate"


def engine(hass, on=True, **zone):
    rt = SimpleNamespace(options={}, speech=SimpleNamespace(guest_mode=False, async_say=AsyncMock()), timeline=Mock(),
                         watches=SimpleNamespace(unchanged=AsyncMock(return_value=False), _prints={}, gate=None,
                                                 _attachment=AsyncMock(return_value={"media_content_id": "x", "media_content_type": "image/jpeg"}),
                                                 spend=Mock(return_value=True)))
    store = Items(hass, "tidy-test", "tidy", KINDS["tidy"]["defaults"])
    item = store.upsert({"name": "Living room", "camera": "camera.lounge", "say": True, **zone})
    hass.states.async_set("camera.lounge", "idle", {"friendly_name": "Lounge"})
    return TidyChecks(hass, store, {"tidy_checks": on}, lambda: rt), item, rt


def answer(tidy, mess=""):
    return AsyncMock(return_value={"data": {"tidy": tidy, "mess": mess}})


def test_helpers():
    assert check_times("17:30, 7.05 and 25:00") == {"17:30", "07:05"}
    zone = {"name": "Living room"}
    assert matches(zone, None) and matches(zone, "the house") and matches(zone, "the living room")
    assert not matches(zone, "kitchen")


async def test_messy_is_said_and_logged_then_thanked_when_tidy(hass):
    obj, item, rt = engine(hass)
    with patch(GEN, new=answer(False, "Toys on the floor.")):
        result = await obj.async_check(item, "time")
    assert result == {"zone": "Living room", "tidy": False, "mess": "Toys on the floor"}
    rt.speech.async_say.assert_awaited_once()
    assert "could do with a tidy: Toys on the floor." in rt.speech.async_say.await_args.args[0]
    assert item["messy"] is True and item["last_said"]
    rt.timeline.add.assert_called_once()
    with patch(GEN, new=answer(True)):
        assert (await obj.async_check(item, "quiet"))["tidy"] is True
    assert "tidy now" in rt.speech.async_say.await_args.args[0]
    assert item["messy"] is False and item["reminders"] == 0


async def test_asked_by_voice_answers_without_speaking_and_checks_every_zone(hass):
    obj, item, rt = engine(hass, on=True)
    obj.items.upsert({"name": "The drive", "camera": "camera.lounge", "spot": "drive"})
    with patch(GEN, new=answer(False, "bikes left out")) as gen:
        result = await obj.async_check_all("is the house tidy")
    assert gen.await_count == 2 and result["all_tidy"] is False
    assert result["needs_a_tidy"] == ["Living room", "The drive"]
    rt.speech.async_say.assert_not_awaited()
    assert rt.watches._attachment.await_args_list[1].args == ("camera.lounge", "drive")
    with patch(GEN, new=answer(True)) as gen:
        result = await obj.async_check_all("the drive")
    assert gen.await_count == 1 and result["zones"][0]["zone"] == "The drive"
    assert "error" in await obj.async_check_all("the attic")


async def test_switched_off_guest_mode_and_outside_times_skip_without_ai(hass):
    obj, item, rt = engine(hass, on=False)
    with patch(GEN, new=answer(False)) as gen:
        assert "skipped" in await obj.async_check(item, "time")
        obj.options = {"tidy_checks": True}
        rt.speech.guest_mode = True
        assert "skipped" in await obj.async_check(item, "time")
        rt.speech.guest_mode = False
        item["times"] = "03:00-03:01" if dt_util.now().strftime("%H:%M") != "03:00" else "04:00-04:01"
        assert "skipped" in await obj.async_check(item, "time")
        assert (await obj.async_check(item, "try", force=True))["tidy"] is False  # Try always looks
    assert gen.await_count == 1


async def test_unchanged_picture_reuses_the_last_answer(hass):
    obj, item, rt = engine(hass)
    with patch(GEN, new=answer(False, "cups")) as gen:
        await obj.async_check(item, "time")
        rt.watches.unchanged.return_value = True
        result = await obj.async_check(item, "time")
    assert gen.await_count == 1 and result["mess"] == "cups"


async def test_invalid_ai_answer_changes_nothing(hass):
    obj, item, rt = engine(hass)
    with patch(GEN, new=AsyncMock(return_value={"data": {"tidy": "maybe"}})):
        assert "error" in await obj.async_check(item, "time")
    assert item["messy"] is None
    rt.speech.async_say.assert_not_awaited()


async def test_room_going_quiet_triggers_one_look(hass, freezer):
    obj, item, rt = engine(hass, motion=["binary_sensor.lounge_motion"], after_minutes=10)
    hass.states.async_set("binary_sensor.lounge_motion", "on")
    await obj.async_start()
    try:
        with patch(GEN, new=answer(True)) as gen:
            hass.states.async_set("binary_sensor.lounge_motion", "off")
            await hass.async_block_till_done()
            freezer.tick(timedelta(minutes=5))
            hass.states.async_set("binary_sensor.lounge_motion", "on")  # back in: the wait starts again
            hass.states.async_set("binary_sensor.lounge_motion", "off")
            await hass.async_block_till_done()
            freezer.tick(timedelta(minutes=6))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
            assert gen.await_count == 0
            freezer.tick(timedelta(minutes=5))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
            assert gen.await_count == 1
    finally:
        obj.async_stop()


async def test_switching_off_cancels_a_pending_look(hass, freezer):
    obj, item, rt = engine(hass, motion=["binary_sensor.lounge_motion"], after_minutes=1)
    hass.states.async_set("binary_sensor.lounge_motion", "on")
    await obj.async_start()
    try:
        with patch(GEN, new=answer(True)) as gen:
            hass.states.async_set("binary_sensor.lounge_motion", "off")
            await hass.async_block_till_done()
            obj.options = {"tidy_checks": False}
            freezer.tick(timedelta(minutes=2))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
            assert gen.await_count == 0
    finally:
        obj.async_stop()


async def test_reminders_stop_after_the_limit(hass):
    obj, item, rt = engine(hass, remind_minutes=30)
    with patch(GEN, new=answer(False, "shoes")):
        await obj.async_check(item, "time")
        now = dt_util.utcnow()
        for _ in range(MAX_REMINDERS):
            assert obj._reminder_due(item, now + timedelta(minutes=31))
            await obj.async_check(item, "reminder")
            now = dt_util.parse_datetime(item["last_said"])
    assert item["reminders"] == MAX_REMINDERS
    assert not obj._reminder_due(item, now + timedelta(hours=5))
    assert rt.speech.async_say.await_args.args[0].startswith("Reminder: Living room still needs a tidy")


async def test_scheduled_time_triggers_a_look(hass, freezer):
    freezer.move_to("2026-12-01 16:59:30+00:00")
    obj, item, rt = engine(hass, check_at=dt_util.as_local(dt_util.parse_datetime("2026-12-01 17:00:00+00:00")).strftime("%H:%M"))
    await obj.async_start()
    try:
        with patch(GEN, new=answer(True)) as gen:
            freezer.tick(timedelta(seconds=30))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
            assert gen.await_count == 1
    finally:
        obj.async_stop()


@pytest.mark.parametrize("on", [True, False])
async def test_voice_tool_only_when_switched_on(hass, on):
    from custom_components.sentient import llm_api

    rt = SimpleNamespace(options={"tidy_checks": on}, tidy=SimpleNamespace(enabled=on))
    with patch.object(llm_api, "_runtime", return_value=rt):
        assert llm_api._tidy_on(hass) is on
