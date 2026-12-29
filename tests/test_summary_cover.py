"""Cover for a Frigate summary that never comes: Sentient watches that alert's clip itself.

24 Dec, one house: Google refused Frigate's request (429) for a gate alert. Frigate gave up after its retries, so the alert
was never described anywhere.
"""

import asyncio
from datetime import timedelta
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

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
    assert cw.recovered_summaries == {"event": 1, "review": 0}
    cw._message(_review(kind="genai", metadata=note))
    await hass.async_block_till_done()
    assert len(cw.items) == 1 and not ai


@pytest.mark.parametrize("mismatch", ["id", "camera", "start_time", "end_time", "severity", "detections", "zones",
                                     "objects", "empty"])
async def test_cover_does_not_reuse_uncertain_metadata(hass, aioclient_mock, tmp_path, mismatch):
    entry = await _setup(hass, tmp_path, **COVER)
    cw = entry.runtime_data.clipwatch
    ai = _ai(hass, SEEN)
    recovered = json.loads(_review(kind="genai", metadata=NOTE).payload)["after"]
    if mismatch == "detections":
        recovered["data"]["detections"] = ["other"]
    elif mismatch == "zones":
        recovered["data"]["zones"] = ["other"]
    elif mismatch == "objects":
        recovered["data"]["objects"] = ["cat"]
    elif mismatch == "empty":
        recovered["data"]["metadata"] = {}
    else:
        recovered[mismatch] = "other"
    aioclient_mock.get("http://frigate:5000/api/review/event/ev1", json=recovered)
    aioclient_mock.get("http://frigate:5000/api/review/rev1", json=recovered)
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    cw._message(_review())
    await _wait(hass)
    assert len(ai) == 1 and len(cw.items) == 1 and cw.items[0]["cover"] is True
    assert cw.recovered_summaries == {"event": 0, "review": 0}


@pytest.mark.parametrize("reason", ["wrong review", "missing", "not summarised"])
async def test_exact_review_id_recovers_a_summary_when_event_lookup_cannot(hass, aioclient_mock, tmp_path, reason):
    """The local API already holds the finished review, so don't pay to watch its video again."""
    entry = await _setup(hass, tmp_path, **COVER, clip_second_look=True)
    cw = entry.runtime_data.clipwatch
    ai = _ai(hass, SEEN)
    note = {"shortSummary": "A person tried the door", "potential_threat_level": 2}
    exact = json.loads(_review(kind="genai", metadata=note).payload)["after"]
    event_path = "http://frigate:5000/api/review/event/ev1"
    if reason == "missing":
        aioclient_mock.get(event_path, status=404)
    elif reason == "wrong review":
        aioclient_mock.get(event_path, json={**exact, "id": "other"})
    else:
        aioclient_mock.get(event_path, json={**exact, "data": {**exact["data"], "metadata": None}})
    aioclient_mock.get("http://frigate:5000/api/review/rev1", json=exact)
    cw._message(_review())
    await _wait(hass)
    assert not ai and len(cw.items) == 1
    item = cw.items[0]
    assert item["summary"] == "A person tried the door." and item["event"] == "ev1"
    assert item["kind"] == "suspicious" and item["threat"] == 2 and item["worth"] is True
    assert "cover" not in item and cw.recovered_summaries == {"event": 0, "review": 1}
    cw._message(_review(kind="genai", metadata=note))
    await hass.async_block_till_done()
    assert not ai and len(cw.items) == 1


async def test_exact_review_fallback_does_not_reuse_another_detection_or_review(hass, aioclient_mock, tmp_path):
    """A previous summary from the same camera is not proof about any subsequent review."""
    entry = await _setup(hass, tmp_path, **COVER)
    cw = entry.runtime_data.clipwatch
    ai = _ai(hass, SEEN)
    recovered = json.loads(_review(kind="genai", metadata=NOTE).payload)["after"]
    aioclient_mock.get("http://frigate:5000/api/review/event/ev1", status=404)
    aioclient_mock.get("http://frigate:5000/api/review/rev1", json=recovered)
    cw._message(_review())
    await _wait(hass)
    assert not ai and len(cw.items) == 1

    cw._covered.clear()
    next_review = {**recovered, "id": "rev2", "data": {**recovered["data"], "metadata": None,
                                                     "detections": ["ev2"]}}
    aioclient_mock.get("http://frigate:5000/api/review/event/ev2", json=recovered)
    aioclient_mock.get("http://frigate:5000/api/review/rev2", json=recovered)
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    cw._message(SimpleNamespace(payload=json.dumps({"type": "end", "after": next_review})))
    await _wait(hass)
    assert len(ai) == 1 and len(cw.items) == 2
    assert cw.items[0]["review"] == "rev2" and cw.items[0]["event"] == "ev2"
    assert cw.items[0]["cover"] is True and cw.items[0]["kind"] == "suspicious"
    assert cw.recovered_summaries == {"event": 0, "review": 1}



@pytest.mark.parametrize("change", ["privacy", "guest", "settings"])
async def test_cover_stops_before_exact_review_lookup_if_context_changes(hass, tmp_path, change):
    entry = await _setup(hass, tmp_path, **COVER)
    rt = entry.runtime_data
    cw = rt.clipwatch
    ai = _ai(hass, SEEN)
    first_response = MagicMock(status=200)

    async def wrong_review():
        if change == "privacy":
            rt.speech._privacy_generation += 1
        elif change == "guest":
            rt.speech._guest_generation = getattr(rt.speech, "_guest_generation", 0) + 1
            rt.speech.guest_mode = True
        else:
            cw.options = {**cw.options, "clip_scope": "all"}
        return {"id": "other"}

    first_response.json = AsyncMock(side_effect=wrong_review)
    manager = MagicMock()
    manager.__aenter__.return_value = first_response
    session = MagicMock()
    session.get.return_value = manager
    cw._message(_review())
    with patch("custom_components.sentient.clipwatch.async_get_clientsession", return_value=session):
        await _wait(hass)
    assert session.get.call_count == 1  # no second network read or model call
    assert not ai and not cw.items


async def test_cover_drops_a_queued_review_after_privacy_changes(hass, tmp_path):
    entry = await _setup(hass, tmp_path, **COVER)
    rt = entry.runtime_data
    cw = rt.clipwatch
    ai = _ai(hass, SEEN)
    cw._message(_review())
    rt.speech._privacy_generation += 1
    with patch("custom_components.sentient.clipwatch.async_get_clientsession") as client:
        await _wait(hass)
    assert not client.called and not ai and not cw.items


async def test_exact_recovery_preserves_a_needed_second_look(hass, aioclient_mock, tmp_path):
    entry = await _setup(hass, tmp_path, **COVER, clip_second_look=True)
    cw = entry.runtime_data.clipwatch
    ai = _ai(hass, {"summary": "A person stood there", "kind": "visitor", "worth": False})
    note = {"shortSummary": "A person stands by the gate", "potential_threat_level": 1}
    exact = json.loads(_review(kind="genai", metadata=note).payload)["after"]
    aioclient_mock.get("http://frigate:5000/api/review/event/ev1", status=404)
    aioclient_mock.get("http://frigate:5000/api/review/rev1", json=exact)
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    cw._message(_review())
    await _wait(hass)
    assert len(ai) == 1  # a real second look, not a repeat of the same description
    assert cw.items[0]["threat"] == 1 and cw.items[0]["kind"] == "suspicious" and cw.items[0]["worth"] is True
    assert "cover" not in cw.items[0] and cw.recovered_summaries["review"] == 1


async def test_exact_review_lookup_deadline_still_runs_ordinary_cover(hass, tmp_path):
    entry = await _setup(hass, tmp_path, **COVER)
    cw = entry.runtime_data.clipwatch
    first = MagicMock(status=404)
    second = MagicMock(status=200)

    async def stalls():
        await asyncio.Event().wait()

    second.json = AsyncMock(side_effect=stalls)
    managers = [MagicMock(), MagicMock()]
    managers[0].__aenter__.return_value = first
    managers[1].__aenter__.return_value = second
    session = MagicMock()
    session.get.side_effect = managers
    cw._message(_review())
    with patch("custom_components.sentient.clipwatch.COVER_LOOKUP_TIMEOUT", .05), \
            patch("custom_components.sentient.clipwatch.async_get_clientsession", return_value=session), \
            patch.object(cw, "_ask_ai", AsyncMock(return_value=SEEN)) as model:
        await _wait(hass)
    assert session.get.call_count == 2 and model.await_count == 1
    assert cw.items[0]["cover"] is True and cw.recovered_summaries == {"event": 0, "review": 0}
