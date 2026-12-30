"""1.78 feature health: every feature gets a badge (working, quiet, new, a problem, off) from what Sentient already
counts, its AI jobs over the last 7 days come from the AI gate, and the Mind sensor carries only the totals."""

from datetime import timedelta
from unittest.mock import Mock

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.ai import PURPOSE_DAYS, AIGate
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.usage import Usage, totals

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00", "briefings": True, "curiosity": True,
           "welcome_home": True, "tidy_checks": True}


def _day(days_ago: int) -> str:
    return (dt_util.now().date() - timedelta(days=days_ago)).isoformat()


def _usage(hass, options=None, gate=None) -> Usage:
    usage = Usage(hass, "fh", {**OPTIONS, **(options or {})}, lambda: None)
    usage._save = Mock()
    return usage


def _gate(hass, options=None) -> AIGate:
    gate = AIGate(hass, "fh", options or {})
    gate._save = Mock()
    return gate


def _row(report, feature):
    return next(r for r in report["features"] if r["id"] == feature)


async def test_badges_follow_use_ai_jobs_and_switches(hass: HomeAssistant) -> None:
    usage = _usage(hass)
    usage.days = {_day(20): {"curiosity": 1}, _day(2): {"briefings": 3}}
    usage.last = {"curiosity": _day(20), "briefings": _day(2)}
    gate = _gate(hass)
    gate.counts = {"welcome": 2, "question": 4, "self-test": 7}
    out = usage.health(gate)
    assert _row(out, "briefings")["status"] == "working" and _row(out, "briefings")["used_week"] == 3
    # no use counted, but it asked the AI this week: it's doing its job
    assert _row(out, "welcome")["status"] == "working" and _row(out, "welcome")["ai_week"] == 2
    assert _row(out, "cameras")["ai_week"] == 4  # a camera look someone asked for
    quiet = _row(out, "curiosity")
    assert quiet["status"] == "quiet" and quiet["why"] == "nothing has used it for 7 days"
    assert _row(out, "books")["status"] == "off"
    # Sentient's own jobs aren't put on a feature
    assert out["other_ai"] == {"self-test": 7}
    # the ones needing a look come first, switched-off ones last
    statuses = [r["status"] for r in out["features"]]
    assert statuses.index("quiet") < statuses.index("working") < statuses.index("off")
    assert out["totals"] == totals(out["features"])
    assert out["totals"]["quiet"] >= 1 and out["totals"]["working"] >= 2


async def test_too_soon_to_call_anything_quiet(hass: HomeAssistant) -> None:
    usage = _usage(hass)
    usage.days = {_day(1): {"briefings": 1}}  # counting began yesterday
    usage.last = {"briefings": _day(1)}
    out = usage.health(_gate(hass))
    assert _row(out, "curiosity")["status"] == "new"
    assert out["totals"]["quiet"] == 0


async def test_quiet_days_setting(hass: HomeAssistant) -> None:
    usage = _usage(hass, {"feature_quiet_days": 14})
    usage.days = {_day(30): {"curiosity": 1}, _day(10): {"curiosity": 1}}
    usage.last = {"curiosity": _day(10)}
    out = usage.health(_gate(hass))
    assert out["quiet_days"] == 14
    assert _row(out, "curiosity")["status"] == "working"  # used 10 days ago, within 14
    usage.options["feature_quiet_days"] = 7
    assert _row(usage.health(_gate(hass)), "curiosity")["status"] == "quiet"


async def test_problems_failing_ai_and_spent_allowance(hass: HomeAssistant) -> None:
    usage = _usage(hass)
    usage.days = {_day(20): {"briefings": 1}}
    gate = _gate(hass, {"budget_cameras": 2})
    gate.counts = {"welcome": 1, "tidy checks": 2}
    gate.fails_in_row = 5
    out = usage.health(gate)
    assert _row(out, "welcome")["status"] == "problem"
    assert _row(out, "welcome")["why"] == "its AI isn't answering"
    gate.fails_in_row = 0
    out = usage.health(gate)
    tidy = _row(out, "tidy")
    assert tidy["status"] == "problem" and tidy["why"] == "its AI allowance is used up for today"
    assert out["features"][0]["status"] == "problem"


async def test_ai_gate_keeps_a_week_of_jobs_by_kind(hass: HomeAssistant, freezer) -> None:
    gate = _gate(hass)
    freezer.move_to(dt_util.now().replace(hour=12))
    gate.day = dt_util.now().date().isoformat()
    for day in range(10, 0, -1):
        gate.counts = {"welcome": 1, "doorbell": day}
        gate.day = _day(day)
        gate._roll()  # midnight: yesterday's counts are kept by kind
    gate.counts = {"welcome": 2}
    week = gate.week_by_purpose()
    # today plus the 6 days before it, nothing older
    assert week["welcome"] == 2 + 6
    assert week["doorbell"] == sum(range(1, 7))
    assert len(gate.purpose_days) <= PURPOSE_DAYS
    # and they survive a restart
    saved = gate._storage_data()
    again = _gate(hass)
    again._store.async_load = _loader(saved)
    await again.async_start()
    assert again.week_by_purpose() == week


def _loader(data):
    async def load():
        return data
    return load


async def test_mind_details_and_sensor_carry_feature_health(hass: HomeAssistant, hass_ws_client) -> None:
    hass.states.async_set("assist_satellite.kitchen", "idle", {"friendly_name": "Kitchen"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    rt.usage.hit("briefings")
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "sentient/mind/details"})
    details = (await client.receive_json())["result"]
    features = details["features"]
    assert _row(features, "briefings")["status"] == "working"
    assert _row(features, "books")["status"] == "off"
    assert features["quiet_days"] == 7
    from homeassistant.helpers import entity_registry as er

    mind_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_mind")
    attrs = hass.states.get(mind_id).attributes.get("features") or {}
    # only the totals the dashboard ring needs; each feature's row stays on the Mind page
    assert set(attrs) == {"on", "working", "quiet", "new", "problem"}
    assert all(isinstance(v, int) for v in attrs.values()) and attrs["on"] >= 3


async def test_a_feature_that_works_without_a_word_is_not_called_unused(hass: HomeAssistant) -> None:
    """29 Dec, on the house: heating was "quiet, nothing has used it for 7 days" an hour after it warmed the house."""
    from custom_components.sentient.timeline import Timeline

    timeline, usage = Timeline(hass, "fh"), _usage(hass, {"preheat": True, "window_heating": True})
    await usage.async_start()
    usage.days = {_day(20): {"curiosity": 1}}
    assert _row(usage.health(_gate(hass)), "heating")["status"] == "quiet"
    timeline.add("heating", "Requested Heating at 18° for when people are up", "usually up around 07:02", feature="heating")
    timeline.add("heating", "Heating schedule waited: Heating", "a window is open")  # it did nothing: not counted
    timeline.add("light", "Bathroom fan off", feature="not a feature")
    await hass.async_block_till_done()
    out = usage.health(_gate(hass))
    assert _row(out, "heating")["status"] == "working" and _row(out, "heating")["used_week"] == 1
    assert _row(out, "window_heating")["status"] == "quiet"
    usage.async_stop()
    timeline.add("heating", "Requested Heating at 18°", feature="heating")
    await hass.async_block_till_done()
    assert usage.days[_day(0)]["heating"] == 1

async def test_house_model_last_learning_is_counted_once_without_fabricating_usage(hass: HomeAssistant) -> None:
    from custom_components.sentient.house_model import HouseModel
    from types import SimpleNamespace

    options = {"house_model": True, "door_camera": "camera.porch", "announce_visitors": False}
    usage = _usage(hass, options)
    model = HouseModel(hass, "fh", options, lambda: None)
    usage._rt = lambda: SimpleNamespace(house_model=model, lists={})
    usage.days = {_day(20): {"curiosity": 1}}
    model.learned_at = dt_util.utcnow().isoformat()
    assert _row(usage.health(), "house_model")["status"] == "quiet"
    model.usuals = {"sensor.temperature": {"usual": 20}}
    row = _row(usage.health(), "house_model")
    assert row["status"] == "working" and row["last_used"] == _day(0)
    assert row["used_week"] == 1 and "house_model" not in usage.last
    assert next(r for r in usage.report()["used"] if r["id"] == "house_model")["used_this_month"] == 1
    usage.hit("house_model")
    assert _row(usage.health(), "house_model")["used_week"] == 1
    usage.days[_day(0)].pop("house_model")
    usage.last.pop("house_model")
    model.problem = "history could not be read"
    assert _row(usage.health(), "house_model")["status"] == "quiet"
    # Quiet logging is still a functioning visitor feature.
    usage.hit("visitors")
    assert _row(usage.health(), "visitors")["status"] == "working"
    usage.options["door_camera"] = None
    assert _row(usage.health(), "visitors")["status"] == "off"
