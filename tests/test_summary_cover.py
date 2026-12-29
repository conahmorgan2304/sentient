"""Cover for a Frigate summary that never comes: Sentient watches that alert's clip itself.

24 Dec, one house: Google refused Frigate's request (429) for a gate alert. Frigate gave up after its retries, so the alert
was never described anywhere.
"""

from datetime import timedelta
import json

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.sentient import clipwatch
from tests.test_clipwatch import CLIP, WATCH, _ai, _review, _setup

COVER = {**WATCH, "clip_source": "frigate", "clip_cover": True}
SEEN = {"summary": "A person looked into a parked car", "kind": "suspicious", "worth": True}
NOTE = {"shortSummary": "A van stopped at the gate", "potential_threat_level": 0}


async def _wait(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=clipwatch.COVER_AFTER + 1))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_missing_summary_is_covered_once(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **COVER)
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    ai = _ai(hass, SEEN)
    cw = entry.runtime_data.clipwatch
    cw._message(_review())
    cw._message(_review())  # MQTT can repeat itself
    await hass.async_block_till_done()
    assert not ai and not cw.items  # Frigate gets its chance first
    await _wait(hass)
    assert len(ai) == 1 and len(cw.items) == 1
    item = cw.items[0]
    assert item["cover"] is True and item["kind"] == "suspicious" and item["worth"] is True and item["review"] == "rev1"
    cw._message(_review(kind="genai", metadata=NOTE))  # it turns up after all: not written down twice
    await hass.async_block_till_done()
    assert len(cw.items) == 1


async def test_no_cover_when_the_summary_comes(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **COVER)
    ai = _ai(hass, SEEN)
    cw = entry.runtime_data.clipwatch
    cw._message(_review())
    cw._message(_review(kind="genai", metadata=NOTE))
    await _wait(hass)
    assert not ai and [i["summary"] for i in cw.items] == ["A van stopped at the gate."] and "cover" not in cw.items[0]


async def test_an_empty_summary_still_gets_cover(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **COVER)
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    ai = _ai(hass, SEEN)
    cw = entry.runtime_data.clipwatch
    cw._message(_review())
    cw._message(_review(kind="genai", metadata={}))
    await _wait(hass)
    assert len(ai) == 1 and cw.items[0]["cover"] is True


@pytest.mark.parametrize(("options", "review"), [
    ({"clip_cover": False}, {}),
    ({"clip_source": "sentient"}, {}),
    ({"clip_scope": "all"}, {"severity": "detection"}),
    ({}, {"camera": "garden"}),
])
async def test_nothing_waits_when_there_is_nothing_to_cover(hass: HomeAssistant, tmp_path, options, review) -> None:
    entry = await _setup(hass, tmp_path, **{**COVER, **options})
    _ai(hass, None)
    cw = entry.runtime_data.clipwatch
    cw._message(_review(**review))
    await hass.async_block_till_done()
    assert not cw._waiting


@pytest.mark.parametrize("how", ["off", "forget", "unload"])
async def test_waiting_ends_with_the_setting_a_forget_or_an_unload(hass: HomeAssistant, tmp_path, how) -> None:
    entry = await _setup(hass, tmp_path, **COVER)
    ai = _ai(hass, SEEN)
    cw = entry.runtime_data.clipwatch
    cw._message(_review())
    assert cw._waiting
    if how == "off":
        cw.options = {**cw.options, "clip_cover": False}
    elif how == "forget":
        cw.invalidate()
        assert not cw._waiting
    else:
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert not cw._waiting
    await _wait(hass)
    assert not ai and not cw.items


async def test_cover_keeps_to_the_daily_allowance_and_its_own_pause(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **COVER, budget_clips=1)
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    ai = _ai(hass, SEEN)
    cw = entry.runtime_data.clipwatch

    def review(rid: str) -> dict:
        return {**json.loads(_review().payload)["after"], "id": rid}

    assert "recorded" in await cw.async_watch(review("a"), cover=True)
    assert await cw.async_watch(review("b"), cover=True) == {"skipped": "cooldown"}
    # the next note Frigate does write isn't held up by the cover
    late = {**review("c"), "data": {**review("c")["data"], "metadata": NOTE}}
    assert "recorded" in await cw.async_watch(late, frigate_summary=True)
    cw._covered.clear()
    assert await cw.async_watch(review("d"), cover=True) == {"skipped": "today's clip allowance is used up"}
    assert len(ai) == 1


async def test_missing_mqtt_note_is_recovered_from_frigate_without_another_ai_call(hass, aioclient_mock, tmp_path):
    entry = await _setup(hass, tmp_path, **COVER)
    cw = entry.runtime_data.clipwatch
    ai = _ai(hass, SEEN)
    note = {"shortSummary": "A person tried the door", "potential_threat_level": 2}
    recovered = json.loads(_review(kind="genai", metadata=note).payload)["after"]
    aioclient_mock.get("http://frigate:5000/api/review/event/ev1", json=recovered)
    cw._message(_review())
    await _wait(hass)
    assert not ai and len(cw.items) == 1
    assert cw.items[0]["summary"] == "A person tried the door."
    assert cw.items[0]["kind"] == "suspicious" and cw.items[0]["threat"] == 2
    assert "cover" not in cw.items[0]
    cw._message(_review(kind="genai", metadata=note))
    await hass.async_block_till_done()
    assert len(cw.items) == 1 and not ai


@pytest.mark.parametrize("mismatch", ["id", "camera", "start_time", "end_time", "severity", "detections", "empty"])
async def test_cover_does_not_reuse_uncertain_metadata(hass, aioclient_mock, tmp_path, mismatch):
    entry = await _setup(hass, tmp_path, **COVER)
    cw = entry.runtime_data.clipwatch
    ai = _ai(hass, SEEN)
    recovered = json.loads(_review(kind="genai", metadata=NOTE).payload)["after"]
    if mismatch == "detections":
        recovered["data"]["detections"] = ["other"]
    elif mismatch == "empty":
        recovered["data"]["metadata"] = {}
    else:
        recovered[mismatch] = "other"
    aioclient_mock.get("http://frigate:5000/api/review/event/ev1", json=recovered)
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    cw._message(_review())
    await _wait(hass)
    assert len(ai) == 1 and len(cw.items) == 1 and cw.items[0]["cover"] is True
