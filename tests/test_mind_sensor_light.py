"""1.73: a lighter Mind sensor. Measured 19 Dec on a real house: 21 KB of attributes, rewritten every minute even
when nothing had changed, so every tablet and every card that redraws on the sensor did the work each minute, and
the learning measures (which go through every kept camera event) were worked out each time though nothing read them.
Now the sensor keeps what cards read and changes only when something has; the Mind page fetches the rest."""

import json
from datetime import timedelta
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from tests.test_phase1 import _setup


def _mind_id(hass: HomeAssistant, entry) -> str:
    return er.async_get(hass).async_get_entity_id("sensor", "sentient", f"{entry.entry_id}_mind")


async def test_a_quiet_minute_sends_nothing(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass, voice_timing_diagnostics=True)
    mind = _mind_id(hass, entry)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=1, seconds=1))  # its self-checks fill in once
    await hass.async_block_till_done()
    changes = []
    hass.bus.async_listen("state_changed", lambda e: changes.append(e) if e.data["entity_id"] == mind else None)
    for minutes in (2, 3, 4):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes, seconds=1))
        await hass.async_block_till_done()
    assert changes == []
    # something new is still published straight away
    entry.runtime_data.reflection.last = {"time": dt_util.utcnow().isoformat(), "memories": ["The bins go out on Tuesdays."]}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5, seconds=1))
    await hass.async_block_till_done()
    assert len(changes) == 1
    assert hass.states.get(mind).attributes["learned_overnight"] == ["The bins go out on Tuesdays."]


async def test_the_sensor_keeps_what_cards_read(hass: HomeAssistant) -> None:
    entry = await _setup(hass, voice_timing_diagnostics=True, self_test="quick")
    rt = entry.runtime_data
    rt.selftest.last = {"time": "2026-12-19T03:25:00+00:00", "results": [
        {"key": str(i), "kind": "query", "question": "What was the latest reading?", "right": i % 3 > 0,
         "expected": "A recent reading", "ms": 10, "answer": "Long answer " * 50} for i in range(30)],
        "history": [{"time": "earlier", "right": 1, "total": 2}] * 30}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=1, seconds=1))
    await hass.async_block_till_done()
    attrs = hass.states.get(_mind_id(hass, entry)).attributes
    # what the built-in dashboard, the hub, screen and live cards read
    assert attrs["self_test"]["total"] == 30 and attrs["self_test"]["right"] == 20
    assert "clean_rate" in attrs["reliability"] or attrs["reliability"] == {"enabled": False}
    for key in ("ai", "self", "thoughts", "lessons", "appliances", "wondering", "asked", "voice_timings", "guest_mode"):
        assert key in attrs, key
    assert len(json.dumps(dict(attrs))) < 8000


async def test_the_page_gets_the_detail_and_only_administrators_the_learning_measures(
        hass: HomeAssistant, hass_ws_client, hass_read_only_access_token) -> None:
    entry = await _setup(hass, self_test="quick")
    rt = entry.runtime_data
    rt.selftest.last = {"time": "2026-12-19T03:25:00+00:00", "results": [
        {"key": "1", "kind": "query", "question": "Is the gate shut?", "right": True, "expected": "yes", "ms": 10,
         "answer": "Yes, the gate is shut."}], "history": [{"time": "earlier", "right": 1, "total": 1}]}
    from custom_components.sentient import sensor

    with patch.object(sensor, "mind_learning", wraps=sensor.mind_learning) as learning:
        admin = await hass_ws_client(hass)
        for n in (1, 2):
            await admin.send_json({"id": n, "type": "sentient/mind/details"})
            out = (await admin.receive_json())["result"]
        assert learning.call_count == 1  # worked out at most once a minute, however often the page asks
    assert out["self_test"]["results"][0]["answer"] == "Yes, the gate is shut."  # administrators: the full run
    for key in ("learning_effectiveness", "incident_review_quality", "security_review_quality", "cognitive_shadow",
                "action_intents", "overnight_learning", "reliability", "cognitive_authority", "speech_deliveries"):
        assert key in out, key

    reader = await hass_ws_client(hass, hass_read_only_access_token)
    await reader.send_json({"id": 1, "type": "sentient/mind/details"})
    seen = (await reader.receive_json())["result"]
    assert seen["self_test"]["results"][0]["question"] == "Is the gate shut?"
    assert "answer" not in seen["self_test"]["results"][0]  # what the sensor used to show anyone, no more
    assert "learning_effectiveness" not in seen and "speech_deliveries" not in seen
