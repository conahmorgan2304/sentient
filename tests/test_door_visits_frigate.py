"""Someone reaching the door is described from Frigate's own summary when Frigate writes the door camera's (1.71.0).

18 Dec: 15 of the day's 33 AI calls were Sentient looking at people walking up to the front door, while Frigate
summarised the same moments itself.
"""

from datetime import timedelta
from unittest.mock import patch

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

from tests.test_zone_visits import ZONE, _ai, _flip, _house

FRIGATE = {"clip_watch": True, "clip_cameras": ["camera.doorbell"], "clip_source": "frigate"}


def _review(summary: str, *, threat: int = 0, camera: str = "doorbell", ago: float = 20, rid: str = "rev1") -> dict:
    start = dt_util.utcnow().timestamp() - ago
    return {"id": rid, "camera": camera, "start_time": start, "end_time": start + 15, "severity": "alert",
            "data": {"detections": ["ev1"], "zones": ["frontdoor_zone"], "objects": ["person"],
                     "metadata": {"shortSummary": summary, "potential_threat_level": threat}}}


async def _frigate_house(hass: HomeAssistant, *, mqtt: bool = True):
    entry = await _house(hass, **FRIGATE)
    if mqtt:
        entry.runtime_data.clipwatch.via = "mqtt"
    return entry


async def test_a_walk_up_waits_for_frigate_and_takes_its_description(hass: HomeAssistant) -> None:
    entry = await _frigate_house(hass)
    rt = entry.runtime_data
    ai = _ai(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        await _flip(hass, ZONE, "on")
    assert ai == []  # no AI look of Sentient's own
    visit = rt.visitors.log[0]
    assert visit["summary_pending"] is True and visit["description"] == "someone at the door"
    assert len(said) == 1  # still announced at once, plainly
    out = await rt.clipwatch.async_watch(_review("A delivery driver left a parcel by the front door"),
                                         frigate_summary=True)
    await hass.async_block_till_done()
    assert "recorded" in out and ai == []
    assert "summary_pending" not in visit and visit["described_by"] == "frigate"
    assert visit["description"] == "a delivery driver left a parcel by the front door"
    assert visit["kind"] == "delivery" and visit["parcel"] is True


async def test_a_suspicious_summary_and_a_later_one_for_another_camera(hass: HomeAssistant) -> None:
    entry = await _frigate_house(hass)
    rt = entry.runtime_data
    _ai(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        await _flip(hass, ZONE, "on")
    visit = rt.visitors.log[0]
    rt.visitors.summary_arrived({"time": dt_util.utcnow().isoformat(), "camera": "gate",
                                 "summary": "A van stopped at the gate.", "kind": "visitor"})
    assert visit["summary_pending"] is True  # another camera's summary isn't this visit's
    rt.visitors.summary_arrived({"time": dt_util.utcnow().isoformat(), "camera": "doorbell",
                                 "summary": "Someone in a hood tried the door handle.", "kind": "suspicious"})
    assert visit["kind"] == "unknown" and visit["description"] == "someone in a hood tried the door handle"
    assert visit["parcel"] is False


async def test_an_old_visit_or_an_old_summary_is_not_matched(hass: HomeAssistant, freezer) -> None:
    entry = await _frigate_house(hass)
    rt = entry.runtime_data
    _ai(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        await _flip(hass, ZONE, "on")
    visit = rt.visitors.log[0]
    old = (dt_util.utcnow() - timedelta(minutes=10)).isoformat()
    rt.visitors.summary_arrived({"time": old, "camera": "doorbell", "summary": "A man left.", "kind": "visitor"})
    assert visit["summary_pending"] is True  # a review that began long before they reached the door
    freezer.tick(timedelta(minutes=20))
    rt.visitors.summary_arrived({"time": dt_util.utcnow().isoformat(), "camera": "doorbell",
                                 "summary": "A man left.", "kind": "visitor"})
    assert visit["description"] == "someone at the door"  # waited too long: left as it was


async def test_without_frigate_summaries_sentient_still_looks(hass: HomeAssistant) -> None:
    await _frigate_house(hass, mqtt=False)  # Frigate's summaries only arrive over MQTT
    ai = _ai(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        await _flip(hass, ZONE, "on")
    assert len(ai) == 1


async def test_sentient_source_or_a_ring_still_looks(hass: HomeAssistant) -> None:
    entry = await _house(hass, clip_watch=True, clip_cameras=["camera.doorbell"], clip_source="sentient")
    entry.runtime_data.clipwatch.via = "mqtt"
    ai = _ai(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        await _flip(hass, ZONE, "on")
    assert len(ai) == 1
    assert "summary_pending" not in entry.runtime_data.visitors.log[0]


async def test_the_bell_first_still_gets_its_own_look(hass: HomeAssistant) -> None:
    entry = await _frigate_house(hass)
    ai = _ai(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        await _flip(hass, "binary_sensor.doorbell", "on")
    assert len(ai) == 1
    assert entry.runtime_data.visitors.log[0]["description"] == "A man in a red coat"


@pytest.mark.parametrize("older_household", [False, True])
async def test_one_summary_is_not_attributed_to_two_possible_visits(
    hass: HomeAssistant, older_household: bool,
) -> None:
    entry = await _frigate_house(hass)
    visitors = entry.runtime_data.visitors
    when = dt_util.utcnow()
    latest = {"time": when.isoformat(), "summary_pending": True, "kind": "unknown",
              "description": "someone at the door", "parcel": False}
    older = {**latest, "time": (when - timedelta(seconds=30)).isoformat()}
    if older_household:
        older.update(household=True, kind="household", description="someone from the house")
    visitors.log.appendleft(older)
    visitors.log.appendleft(latest)
    before = [dict(visit) for visit in visitors.log]
    with (
        patch.object(visitors, "_parcel_alerts", return_value=True),
        patch.object(visitors, "_schedule") as schedule,
        patch.object(visitors, "_save") as save,
    ):
        visitors.summary_arrived({"time": when.isoformat(), "camera": "doorbell",
                                  "summary": "A delivery driver left a parcel.", "kind": "delivery"})
    assert list(visitors.log) == before
    schedule.assert_not_called()
    save.assert_not_called()


@pytest.mark.parametrize("legacy", [False, True])
async def test_delayed_summary_updates_the_exact_visit_not_a_newer_caller(hass, freezer, legacy):
    entry = await _frigate_house(hass)
    rt = entry.runtime_data
    older = {"time": dt_util.utcnow().isoformat(), "summary_pending": True, "kind": "unknown",
             "description": "someone at the door", "parcel": False}
    rt.visitors.log.appendleft(older)
    rt.visitors._save()
    await hass.async_block_till_done()
    old_row = next(row for row in rt.timeline.items if row["kind"] == "visitor")
    freezer.tick(timedelta(seconds=60))
    newer = {"time": dt_util.utcnow().isoformat(), "kind": "visitor",
             "description": "a person in a red coat", "parcel": False}
    rt.visitors.log.appendleft(newer)
    rt.visitors._save()
    await hass.async_block_till_done()
    new_row = next(row for row in rt.timeline.items if row["kind"] == "visitor")
    assert old_row is not new_row
    assert old_row["visit_time"] == older["time"] and new_row["visit_time"] == newer["time"]
    if legacy:
        old_row.pop("visit_time")
        new_row.pop("visit_time")
    before_new = dict(new_row)
    with patch.object(rt.notifier, "door_update") as update:
        rt.visitors.summary_arrived({"time": older["time"], "camera": "doorbell",
                                    "summary": "A delivery driver left a parcel.", "kind": "delivery"})
        assert older["kind"] == "delivery" and older["parcel"]
        assert new_row == before_new
        if legacy:
            assert old_row["text"] == "someone at the door"
            assert update.call_args.args[0] is None
        else:
            assert old_row["text"] == "delivery driver left a parcel" or old_row["text"] == "a delivery driver left a parcel"
            assert update.call_args.args[0] is old_row
            # Relabelling keeps the exact newer visitor and nearby independent
            # security evidence rather than erasing it by timestamp alone.
            rt.timeline.passing("Gate: not announced", "a different observation")
            pending = next(row for row in rt.timeline.items if row.get("passing") == "unsaid")
            assert rt.timeline.relabel_household_visit(older)
            assert old_row["kind"] == "noticed" and new_row == before_new and pending in rt.timeline.items
    assert newer["kind"] == "visitor" and not newer["parcel"]
