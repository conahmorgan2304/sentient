"""Exact retained health entries need no model or calibration."""
from datetime import timedelta

import pytest
from homeassistant.core import SupportsResponse
from homeassistant.util import dt as dt_util

from custom_components.sentient.const import EVENT_HEALTH_CHANGED
from tests.test_digest_trial import ready


async def records(hass, rt):
    rt.timeline._started = dt_util.utcnow() - timedelta(hours=1)
    hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {}})
    hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {"offline:Conservatory sensor": "Conservatory sensor is offline"}})
    await hass.async_block_till_done()
    hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {}})
    await hass.async_block_till_done()
    return list(reversed(rt.timeline.since(24, ["health"], 10)))


async def test_exact_health_digest_no_model_and_no_duplicate_timeline(hass):
    rt = await ready(hass, trial=True)
    items = await records(hass, rt)
    assert [i["text"] for i in items] == ["Conservatory sensor is offline", "Conservatory sensor is back to normal"]
    calls = []

    async def service(call):
        calls.append(call.data)
        return {"data": "The conservatory sensor was offline. No other incidents were recorded."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    result = await rt.upkeep.async_digest(owner="reader")
    assert result["entries"] == 2
    assert "Conservatory sensor was reported offline." in result["digest"]
    assert "Conservatory sensor was reported back to normal." in result["digest"]
    assert not calls and rt.ai.service_attempts == 0
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0
    hass.states.async_set("ai_task.cloud", "unavailable")
    assert (await rt.upkeep.async_digest(owner="reader")) == result  # no provider needed for retained exact facts
    assert len(rt.timeline.since(24, ["digest"], 10)) == 1
    assert not rt.ai.background_trial.rows


@pytest.mark.parametrize("changed", ["mixed", "detail", "style", "rules", "language", "uncertain_recovery", "too_many", "truncated"])
async def test_complex_or_custom_digest_uses_ordinary_provider_after_exact_receipt(hass, changed):
    rt = await ready(hass, trial=False)
    rows = await records(hass, rt)
    calls = []

    async def service(call):
        calls.append(call.data)
        return {"data": "The log contains a device problem and its recovery."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert "was reported offline." in (await rt.upkeep.async_digest(owner="reader"))["digest"]
    assert not calls
    if changed == "mixed":
        rt.timeline.add("visitor", "A visitor left a parcel.")
    elif changed == "detail":
        rows[0]["detail"] = "A more complicated cause"
    elif changed == "style":
        rt.options["personality"] = "cheeky"
    elif changed == "rules":
        rt.options["house_rules"] = "Mention all device problems."
    elif changed == "language":
        hass.config.language = "pl"
    elif changed == "uncertain_recovery":
        rows[1].pop("recovered")
    elif changed == "too_many":
        for i in range(3):
            rt.timeline.add("health", f"Sensor {i} is offline")
    elif changed == "truncated":
        retained = rt.timeline.items
        for _ in range(retained.maxlen - len(retained)):
            retained.append({"kind": "noticed", "time": dt_util.utcnow().isoformat(), "text": "Other activity"})
    result = await rt.upkeep.async_digest(owner="reader")
    assert result["digest"] == "The log contains a device problem and its recovery."
    assert len(calls) == 1
    assert rt.ai.service_attempts == 1


async def test_exact_duplicate_records_do_not_invent_or_delete_distinct_reports(hass):
    from copy import deepcopy
    from custom_components.sentient.upkeep import deterministic_health_digest

    rt = await ready(hass, trial=False)
    rows = await records(hass, rt)
    duplicate = deepcopy(rows[0])
    # Exact copies are one recorded fact; the same text at another timestamp
    # may describe a distinct episode and must survive.
    different = {**duplicate, "time": (dt_util.parse_datetime(duplicate["time"]) - timedelta(minutes=3)).isoformat()}
    rendered = deterministic_health_digest([rows[0], duplicate, rows[1], different])
    assert rendered.count("was reported offline.") == 2
    assert rendered.count("was reported back to normal.") == 1
    assert deterministic_health_digest([rows[0]] * 150) is None
    assert deterministic_health_digest([{**rows[0], "text": "The network is offline — perhaps the router"}]) is None
    assert deterministic_health_digest([{**rows[0], "text": "sensor.foo is offline"}]) is None
    assert deterministic_health_digest([{**rows[1], "time": "not a time"}]) is None
    assert deterministic_health_digest([{**rows[0], "time": (dt_util.utcnow() + timedelta(minutes=1)).isoformat()}]) is None


@pytest.mark.parametrize("answer,expected", [
    ("A visitor left a parcel. No other visitors, faults, tasks, or notable remarks are recorded.", False),
    ("The camera was unavailable. No other incidents were recorded.", False),
    ("The camera was unavailable.", True),
    ("A visitor left a parcel.", True),
])
def test_guard_rejects_unproved_absence_claims_not_actual_records(answer, expected):
    from custom_components.sentient.upkeep import digest_evidence_check

    check = digest_evidence_check(["10:10 [health] The camera was unavailable.",
                                   "10:12 [visitor] A visitor left a parcel."])
    assert check(answer) is expected


async def test_real_routed_mixed_digest_rejects_unsupported_absence(hass):
    rt = await ready(hass, trial=True)
    await records(hass, rt)
    rt.timeline.add("visitor", "A visitor left a parcel.")
    for provider in ("ai_task.cloud", "ai_task.local"):
        for _ in range(24):
            rt.ai._record_outcome({"entity_id": provider, "task_name": "Sentient routing calibration"}, True, 100)
    calls = []

    async def service(call):
        provider = call.data["entity_id"]
        calls.append(provider)
        if provider == "ai_task.local":
            return {"data": "A visitor left a parcel. No other visitors, faults, tasks, or notable remarks are recorded."}
        return {"data": "A visitor left a parcel. The conservatory sensor went offline and recovered."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    result = await rt.upkeep.async_digest()
    assert result["digest"] == "A visitor left a parcel. The conservatory sensor went offline and recovered."
    assert calls == ["ai_task.local", "ai_task.cloud"]
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0
    assert not rt.ai.background_trial.rows


@pytest.fixture(autouse=True)
def routable_long_jobs(monkeypatch):
    """These tests exercise the routing machinery with the briefing and digest, which stay on the usual AI."""
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset())
