"""Frigate classification data and corrections via the existing Security view."""
from datetime import timedelta

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import entity_registry
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.test_reliability import _setup


async def test_frigate_state_receipt_and_one_review_without_camera_calls(hass, hass_ws_client, freezer):
    assert await async_setup_component(hass, "homeassistant", {})
    frigate = MockConfigEntry(domain="frigate", data={"url": "http://frigate.invalid"})
    frigate.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    camera = registry.async_get_or_create("camera", "frigate", "camera", config_entry=frigate).entity_id
    sensor = registry.async_get_or_create("sensor", "frigate", "classifier", config_entry=frigate).entity_id
    hass.states.async_set(camera, "idle")
    async_expose_entity(hass, "conversation", camera, True)
    entry = await _setup(hass, local_visual_states=True, local_visual_sources=[
        {"camera": camera, "sensor": sensor, "kind": "bins", "spot": "Bin pad", "max_age_seconds": 120},
    ])
    rt = entry.runtime_data
    rt.spots.set(camera, "Bin pad", [0.1, 0.1, 0.5, 0.5])
    hass.states.async_set("sun.sun", "below_horizon")
    hass.states.async_set(sensor, "out", {"confidence": .92, "other": "private upstream details"})
    ws = await hass_ws_client(hass)

    async def get(i):
        await ws.send_json({"id": i, "type": "sentient/cameras"})
        reply = await ws.receive_json()
        assert reply["success"]
        return reply["result"]["visual_states"]["sources"][0]

    reading = await get(1)
    assert (reading["report"], reading["confidence"], reading["light"]) == ("out", .92, "night")
    assert reading["spot"] == "Bin pad" and "private upstream details" not in str(reading)
    review = {"type": "sentient/visual_states/review", "source": reading["id"],
              "observation": reading["observation"], "actual": "in"}
    await ws.send_json({"id": 2, **review})
    reviewed = (await ws.receive_json())["result"]["sources"][0]
    assert reviewed["reviews"]["night"] == {"corrected": 1}
    assert reviewed["report"] == "out"
    await ws.send_json({"id": 3, **review})
    assert not (await ws.receive_json())["success"]
    freezer.move_to(dt_util.utcnow() + timedelta(minutes=3))
    ws = await hass_ws_client(hass)
    stale = await get(1)
    assert stale["report"] is None and stale["status"] == "stale_report"

    hass.states.async_set(sensor, "in")
    unscored = await get(2)
    assert unscored["report"] == "in" and unscored["confidence"] is None
    assert unscored["status"] == "confidence_unreported"
    hass.states.async_set(sensor, "person identified")
    assert (await get(3))["report"] is None


async def test_reassigning_camera_or_crop_cannot_carry_local_calibration(hass, hass_ws_client):
    assert await async_setup_component(hass, "homeassistant", {})
    frigate = MockConfigEntry(domain="frigate", data={"url": "http://frigate.invalid"})
    frigate.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    cameras = [registry.async_get_or_create("camera", "frigate", name, config_entry=frigate).entity_id
               for name in ("drive", "garden")]
    sensor = registry.async_get_or_create("sensor", "frigate", "classifier", config_entry=frigate).entity_id
    for camera in cameras:
        hass.states.async_set(camera, "idle")
        async_expose_entity(hass, "conversation", camera, True)
    entry = await _setup(hass, local_visual_states=True, local_visual_sources=[
        {"camera": cameras[0], "sensor": sensor, "kind": "gate"},
    ])
    rt = entry.runtime_data
    row = rt.options["local_visual_sources"][0]
    hass.states.async_set(sensor, "closed", {"confidence": .92})
    ws = await hass_ws_client(hass)

    async def get(i):
        await ws.send_json({"id": i, "type": "sentient/cameras"})
        return (await ws.receive_json())["result"]["visual_states"]["sources"][0]

    async def review(i, observed):
        await ws.send_json({"id": i, "type": "sentient/visual_states/review", "source": observed["id"],
                            "observation": observed["observation"], "actual": "open"})
        return await ws.receive_json()

    original = await get(1)
    assert (await review(2, original))["success"]
    row["camera"] = cameras[1]
    reassigned = await get(3)
    assert reassigned["observation"] != original["observation"] and reassigned["reviews"]["unknown"] == {}
    assert not (await review(4, original))["success"]
    assert (await review(5, reassigned))["success"]

    rt.spots.set(cameras[1], "Garden gate", [0.1, 0.1, 0.5, 0.5])
    row["spot"] = "Garden gate"
    mapped = await get(6)
    assert mapped["spot"] == "Garden gate" and mapped["spot_classifier_input_verified"] is False
    assert mapped["observed_at"] == original["observed_at"] and mapped["reviews"]["unknown"] == {}
    assert not (await review(7, reassigned))["success"]
    assert (await review(8, mapped))["success"]
    row["unknown_threshold"] = .85
    reset = await get(9)
    assert reset["reviews"]["unknown"] == {} and reset["observation"] != mapped["observation"]
