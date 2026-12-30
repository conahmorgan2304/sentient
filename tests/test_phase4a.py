"""Self-test, rain warnings, the dusk hutch check and the night cat watch — each working when on and
doing nothing when off."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.selftest import numbers

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00", "voice_agent": "conversation.ai"}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _ai(hass: HomeAssistant, reply):
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": reply}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


def test_numbers_in_words_and_digits() -> None:
    assert numbers("It's twenty one degrees") == [21.0]
    assert numbers("about 12.6°, feels like eleven") == [12.6, 11.0]


async def test_self_test_finds_a_wrong_answer(hass: HomeAssistant) -> None:
    hass.states.async_set("binary_sensor.door", "off", {"device_class": "door"})
    hass.states.async_set("weather.home", "rainy", {"temperature": 12.4})
    entry = await _setup(hass, self_test="nightly", self_test_household=False)  # the basic set
    replies = {
        "What's the temperature outside right now?": "It's about nineteen degrees outside.",
        "Is anything open?": "No, everything's shut.",
        "What reminders have I got?": "You haven't got any reminders.",
        "What time is it?": f"It's {dt_util.now():%H:%M}.",
    }

    async def converse(hass_, text, cid, context, **kw):
        said = next((answer for question, answer in replies.items() if text.startswith(question)), "I don't know.")
        return SimpleNamespace(response=SimpleNamespace(speech={"plain": {"speech": said}}), conversation_id=cid)

    with patch("homeassistant.components.conversation.async_converse", converse):
        out = await entry.runtime_data.selftest.async_run()
    wrong = [r for r in out["results"] if not r["right"]]
    assert [r["key"] for r in wrong] == ["outside"] and len(out["results"]) == 4
    from custom_components.sentient.repair_lab import question_key

    sample = entry.runtime_data.writeups.last_test
    assert sample["time"] == out["time"]
    original = {r["question"]: r["status"] for r in sample["checks"]}
    assert original[question_key("What's the temperature outside right now?")] == "failed"
    assert original[question_key("Is anything open?")] == "passed"
    assert "nineteen" not in str(sample)  # no new transcript storage
    issues = entry.runtime_data.health.async_check()
    assert any(i["kind"] == "selftest" and "nineteen" in i["text"] for i in issues)
    assert not entry.runtime_data.conversations.recent()  # not remembered as a conversation
    item = next(i for i in entry.runtime_data.timeline.items if i["text"].startswith("Self-test:"))
    assert item["kind"] == "health"  # a wrong answer is house health, so it reaches the phones
    replies["What's the temperature outside right now?"] = "It's about twelve degrees outside."
    with patch("homeassistant.components.conversation.async_converse", converse):
        await entry.runtime_data.selftest.async_run()
    item = next(i for i in entry.runtime_data.timeline.items if i["text"].startswith("Self-test:"))
    assert item["text"] == "Self-test: 4 of 4 answers right" and item["kind"] == "mind"  # a pass isn't sent to phones


async def test_self_test_off(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    assert "skipped" in await entry.runtime_data.selftest.async_run()
    assert entry.runtime_data.selftest.issues() == []


def _forecast(hass: HomeAssistant, condition: str):
    async def get(call: ServiceCall):
        soon = dt_util.utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        return {"weather.home": {"forecast": [{"datetime": soon.isoformat(), "condition": condition,
                                                "precipitation_probability": 80}]}}

    hass.services.async_register("weather", "get_forecasts", get, supports_response=SupportsResponse.ONLY)


async def test_rain_on_the_way_with_a_window_open(hass: HomeAssistant, freezer) -> None:
    hass.states.async_set("weather.home", "cloudy", {"temperature": 12})
    hass.states.async_set("binary_sensor.bedroom_window", "on", {"device_class": "window", "friendly_name": "Bedroom window"})
    entry = await _setup(hass, rain_warnings=True)
    freezer.tick(timedelta(minutes=11))
    said = async_mock_service(hass, "assist_satellite", "announce")
    _forecast(hass, "rainy")
    out = await entry.runtime_data.rain.async_check()
    assert out["rain"] and said[-1].data["message"] == "Rain's on the way in the next hour, and the bedroom window is open."
    assert "skipped" in await entry.runtime_data.rain.async_check()  # once per spell of rain


async def test_rain_off_or_dry_or_shut(hass: HomeAssistant) -> None:
    hass.states.async_set("weather.home", "cloudy", {"temperature": 12})
    hass.states.async_set("binary_sensor.bedroom_window", "on", {"device_class": "window", "friendly_name": "Bedroom window"})
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    _forecast(hass, "rainy")
    assert "skipped" in await entry.runtime_data.rain.async_check()  # off
    entry.runtime_data.rain.options = {**entry.runtime_data.rain.options, "rain_warnings": True}
    hass.states.async_set("binary_sensor.bedroom_window", "off", {"device_class": "window"})
    assert (await entry.runtime_data.rain.async_check())["open"] == []  # nothing open
    assert not said


async def test_hutch_check_and_cat_watch(hass: HomeAssistant, spot_camera) -> None:
    hass.states.async_set("camera.garden", "idle", {"friendly_name": "Garden"})
    hass.states.async_set("sun.sun", "below_horizon")
    hass.states.async_set("binary_sensor.garden_cat_occupancy", "off")
    entry = await _setup(hass, hutch_check=True, cat_watch=True, cat_sensors=["binary_sensor.garden_cat_occupancy"],
                         camera_prefilter=False)
    rt = entry.runtime_data
    rt.spots.set("camera.garden", "rabbit pen", [0.1, 0.4, 0.6, 0.9])
    said = async_mock_service(hass, "assist_satellite", "announce")
    _ai(hass, {"ok": False, "problem": "The hutch door looks open."})
    out = await rt.pets.async_hutch()
    assert out["ok"] is False and said[-1].data["message"] == "The hutch door looks open."
    _ai(hass, {"cat": True})
    hass.states.async_set("binary_sensor.garden_cat_occupancy", "on")
    await hass.async_block_till_done()
    await hass.async_block_till_done()
    assert said[-1].data["message"] == "There's a cat by the hutch."
    assert any("A cat was by the hutch" in i["text"] for i in rt.timeline.items)


async def test_hutch_and_cats_off(hass: HomeAssistant) -> None:
    hass.states.async_set("camera.garden", "idle")
    hass.states.async_set("sun.sun", "below_horizon")
    hass.states.async_set("binary_sensor.garden_cat_occupancy", "off")
    entry = await _setup(hass, cat_sensors=["binary_sensor.garden_cat_occupancy"])
    rt = entry.runtime_data
    rt.spots.set("camera.garden", "rabbit pen", [0.1, 0.4, 0.6, 0.9])
    ai = _ai(hass, {"cat": True})
    assert "skipped" in await rt.pets.async_hutch()
    hass.states.async_set("binary_sensor.garden_cat_occupancy", "on")
    await hass.async_block_till_done()
    assert not ai


def test_spoken_times() -> None:
    from custom_components.sentient.selftest import spoken_times

    assert spoken_times("It's twenty to twelve.") == [11 * 60 + 40]
    assert spoken_times("It's ten to twelve") == [11 * 60 + 50]
    assert spoken_times("half past three") == [3 * 60 + 30]
    assert spoken_times("It's 11:49") == [11 * 60 + 49]
    assert spoken_times("eleven forty-nine") == [11 * 60 + 49]
    assert spoken_times("three o'clock") == [180]


async def test_self_test_sees_the_tools_the_voice_used(hass: HomeAssistant) -> None:
    """16 Nov: every live self-test answer showed no tools, because the test put its own conversation in the skip list
    before asking and the tool results were then never collected — so a failed look-up could still pass."""
    hass.states.async_set("weather.home", "rainy", {"temperature": 12.4})
    entry = await _setup(hass, self_test="nightly", self_test_household=False)
    conv = entry.runtime_data.conversations

    async def converse(hass_, text, cid, context, **kw):
        # the chat log events as Home Assistant fires them; a voice that hands on gets a second, inner id
        for each in (cid, "inner-" + cid):
            conv._chat(each, "content_added", {"content": {"role": "user", "content": text}})
        if text.startswith("What's the temperature"):
            conv._chat("inner-" + cid, "content_added", {"content": {
                "role": "tool_result", "tool_name": "sentient_weather", "tool_result": {"error": "Weather unavailable"}}})
            speech = "It's about twelve degrees outside."
        else:
            conv._chat(cid, "content_added", {"content": {
                "role": "tool_result", "tool_name": "sentient_clock", "tool_result": {"time": "now"}}})
            speech = f"It's {dt_util.now():%H:%M}."
        return SimpleNamespace(response=SimpleNamespace(speech={"plain": {"speech": speech}}), conversation_id=cid)

    with patch("homeassistant.components.conversation.async_converse", converse):
        out = await entry.runtime_data.selftest.async_run()
    by_key = {r["key"]: r for r in out["results"]}
    assert by_key["outside"]["tools"] == ["sentient_weather"]
    assert not by_key["outside"]["right"] and "failed: sentient_weather" in by_key["outside"]["expected"]
    assert by_key["time"]["tools"] == ["sentient_clock"] and by_key["time"]["right"]
    assert conv.test_tools == {} and conv.testing is None
    assert entry.runtime_data.reliability.summary()["turns"] == 0  # still not counted as someone talking


def test_spoken_times_after_a_word_like_at() -> None:
    """9 Dec (live): "last closed at quarter past twelve this morning" was marked wrong for 00:13."""
    from custom_components.sentient.selftest import spoken_times

    assert spoken_times("The back door was last closed at quarter past twelve this morning.") == [15]
    assert spoken_times("It shut at half past three.") == [3 * 60 + 30]
    assert spoken_times("about quarter to nine") == [8 * 60 + 45]
    assert spoken_times("at twenty past six") == [6 * 60 + 20]
