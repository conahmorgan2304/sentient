"""Every speaker run timed end to end from Home Assistant's own pipeline debug runs, and runs that heard nothing.

On 18 Dec three of seven speaker runs ended with no words after 1.5 to 3.8 seconds of speech, and nothing in Sentient
knew, because a run that hears nothing never reaches the agent. These tests feed the same shape of debug run that
Home Assistant keeps (Settings → Voice assistants → Debug) and check what Sentient keeps and shows.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.sentient import voice_runs
from custom_components.sentient.voice_runs import VoiceRuns, parse_run
from tests.test_phase3 import _setup

SAT = "assist_satellite.kitchen"


def _events(start: datetime, *steps, satellite=SAT):
    """Pipeline events as Home Assistant keeps them: (type, seconds after start, data)."""
    out = [{"type": "run-start", "timestamp": start.isoformat(), "data": {"pipeline": "p1", "language": "en",
                                                                        "conversation_id": "c", "satellite_id": satellite}}]
    for kind, after, *data in steps:
        out.append({"type": kind, "timestamp": (start + timedelta(seconds=after)).isoformat(),
                    "data": data[0] if data else None})
    return out


def answered(start, text="turn off the kitchen light", *, local=False, think=0.8, streaming=False):
    steps = [("stt-start", 0.0), ("stt-vad-start", 0.3), ("stt-vad-end", 2.0),
             ("stt-end", 2.4, {"stt_output": {"text": text}}), ("intent-start", 2.4)]
    if streaming:
        steps.append(("intent-progress", 2.4 + think / 2, {"tts_start_streaming": True}))
    steps += [("intent-end", 2.4 + think, {"processed_locally": local,
                                           "intent_output": {"continue_conversation": False}}),
              ("tts-start", 2.4 + think), ("tts-end", 2.6 + think), ("run-end", 2.6 + think)]
    return _events(start, *steps)


def heard_nothing(start, satellite=SAT):
    return _events(start, ("stt-start", 0.0), ("stt-vad-start", 0.2), ("stt-vad-end", 3.0),
                   ("error", 3.4, {"code": "stt-no-text-recognized", "message": "No text recognized"}),
                   ("run-end", 3.4), satellite=satellite)


def test_an_answered_run_is_timed_from_when_you_stop_talking():
    start = dt_util.utcnow()
    row = parse_run(answered(start, local=True))
    assert row["outcome"] == "answered" and row["satellite"] == SAT
    assert row["heard_ms"] == 400  # speech-to-text after the speech ended
    assert row["think_ms"] == 800
    assert row["voice_ms"] == 200
    assert row["wait_ms"] == 1400  # 2.0 s (end of speech) to 3.4 s (reply ready)
    assert row["words"] == 5 and row["local"] is True and row["continued"] is False
    assert "text" not in row and "turn off" not in str(row)  # never the words


def test_a_streamed_reply_starts_when_the_voice_starts_speaking():
    row = parse_run(answered(dt_util.utcnow(), think=2.0, streaming=True))
    assert row["wait_ms"] == 1400  # 2.0 s to 3.4 s, when the streamed voice started, not 4.6 s when it ended
    assert row["voice_ms"] is None


def test_a_run_that_heard_nothing():
    row = parse_run(heard_nothing(dt_util.utcnow()))
    assert row["outcome"] == "no_words" and row["words"] == 0 and row["error"] is None
    assert row["listened_ms"] == 3400 and row["voice_activity_reported"] is True
    assert "wait_ms" not in row


def test_no_activity_event_is_not_proof_of_a_follow_up_or_a_fault():
    now = dt_util.utcnow()
    # Both are no-text runs; no wake stage is not evidence of a follow-up.
    events = _events(now, ("stt-start", 0.0),
                     ("error", 3.0, {"code": "stt-no-text-recognized"}), ("run-end", 3.0))
    row = parse_run(events)
    assert row["outcome"] == "no_words" and row["voice_activity_reported"] is False
    # Some pipelines report an end without a start; that still indicates reported activity.
    events = _events(now, ("stt-start", 0.0), ("stt-vad-end", 1.2),
                     ("error", 3.0, {"code": "stt-no-text-recognized"}), ("run-end", 3.0))
    row = parse_run(events)
    assert row["outcome"] == "no_words" and row["voice_activity_reported"] is True
    assert "conversation_id" not in row and "audio" not in row


def test_unfinished_and_non_listening_runs_are_left():
    start = dt_util.utcnow()
    assert parse_run(answered(start)[:-1]) is None  # no run-end yet
    typed = _events(start, ("intent-start", 0.0), ("intent-end", 0.5, {}), ("run-end", 0.6))
    assert parse_run(typed) is None
    failed = _events(start, ("stt-start", 0.0), ("stt-end", 1.0, {"stt_output": {"text": "hello"}}),
                     ("intent-start", 1.0), ("error", 1.5, {"code": "intent-failed"}), ("run-end", 1.5))
    assert parse_run(failed)["outcome"] == "error" and parse_run(failed)["error"] == "intent-failed"


def _debug(hass: HomeAssistant) -> dict:
    """A stand-in for Home Assistant's assist_pipeline data, with the same pipeline_debug shape."""
    data = SimpleNamespace(pipeline_debug={"p1": {}})
    hass.data["assist_pipeline"] = data
    return data.pipeline_debug["p1"]


def _add(debug: dict, run_id: str, events) -> None:
    debug[run_id] = SimpleNamespace(events=events)


async def _finish(hass: HomeAssistant, entity_id: str = SAT) -> None:
    attrs = {"friendly_name": "Kitchen Assist satellite"}
    hass.states.async_set(entity_id, "listening", attrs)
    hass.states.async_set(entity_id, "idle", attrs)
    await hass.async_block_till_done()


async def test_runs_are_kept_when_a_speaker_finishes_and_shown(hass: HomeAssistant, freezer):
    # starts at midday: just after midnight, runs from five minutes ago belong to yesterday
    debug = _debug(hass)
    old_start = dt_util.utcnow() - timedelta(minutes=30)
    _add(debug, "before", answered(old_start))  # already there when Sentient starts: not counted again
    entry = await _setup(hass)
    hass.states.async_set(SAT, "idle", {"friendly_name": "Kitchen Assist satellite"})
    rt = entry.runtime_data
    now = dt_util.utcnow()
    _add(debug, "r1", answered(now - timedelta(minutes=5), local=True))
    _add(debug, "r2", answered(now - timedelta(minutes=4), think=1.6))
    _add(debug, "r3", answered(now)[:-1])  # still running: picked up next time
    await _finish(hass)
    assert [r["id"] for r in rt.voice_runs.runs] == ["r1", "r2"]
    s = rt.voice_runs.summary()
    assert s["runs"] == 2 and s["answered"] == 2 and s["local"] == 1 and s["no_words"] == 0
    assert s["median_ms"] == 1800  # 1.4 s and 2.2 s
    assert s["slowest_stage"] == "think_ms"
    assert s["speakers"][SAT]["name"] == "Kitchen" and s["speakers"][SAT]["runs"] == 2
    assert s["days"][-1]["runs"] == 2 and len(s["days"]) == 7
    # the Mind sensor carries the compact version for the dashboard's Voice Nodes
    mind = next(st for st in hass.states.async_all("sensor") if "voice_runs" in st.attributes)
    assert mind.attributes["voice_runs"]["speakers"][SAT]["median_ms"] == 1800
    _add(debug, "r3", answered(now))
    await _finish(hass)
    assert [r["id"] for r in rt.voice_runs.runs] == ["r1", "r2", "r3"]
    await _finish(hass)  # nothing new: nothing added twice
    assert len(rt.voice_runs.runs) == 3


async def test_a_speaker_that_keeps_hearing_nothing_shows_in_house_health(hass: HomeAssistant):
    debug = _debug(hass)
    entry = await _setup(hass)
    hass.states.async_set(SAT, "idle", {"friendly_name": "Kitchen Assist satellite"})
    rt = entry.runtime_data
    now = dt_util.utcnow()
    _add(debug, "a", answered(now - timedelta(minutes=9)))
    for i, minutes in enumerate((8, 6, 4)):
        _add(debug, f"n{i}", heard_nothing(now - timedelta(minutes=minutes)))
    await _finish(hass)
    issues = rt.voice_runs.issues()
    assert [i["text"] for i in issues] == [
        "Kitchen heard no words in 3 of its last 4 runs: check its microphone, or the wake word may be going off by itself"]
    rt.health.async_check()
    assert any(i["kind"] == "voice" for i in rt.health.issues)
    assert any("heard no words in 3 of its last 4 runs" in line for line in rt.health.describe())


async def test_no_text_diagnostic_separates_reported_activity_without_suppressing_misses(hass: HomeAssistant):
    runs = VoiceRuns(hass, None, lambda: {}, None)
    now = dt_util.utcnow()
    with_activity = parse_run(heard_nothing(now - timedelta(minutes=1)))
    no_event = parse_run(_events(now - timedelta(minutes=2), ("stt-start", 0.0),
                                 ("error", 3.0, {"code": "stt-no-text-recognized"}), ("run-end", 3.0)))
    old = {k: v for k, v in with_activity.items() if k != "voice_activity_reported"}
    runs.runs.extend([parse_run(answered(now - timedelta(minutes=3))), no_event, with_activity, old])
    expected = {"activity_reported": 1, "no_event_recorded": 1, "unknown": 1}
    assert runs.summary()["miss_evidence"] == expected
    assert runs.summary()["speakers"][SAT]["miss_evidence"] == expected
    assert runs.compact()["speakers"][SAT]["miss_evidence"] == expected
    assert runs.summary()["no_words"] == 3
    issue = runs.issues()[0]
    assert issue["miss_evidence"] == expected and "heard no words in 3 of its last 4 runs" in issue["text"]


async def test_slow_replies_against_the_setting(hass: HomeAssistant):
    debug = _debug(hass)
    entry = await _setup(hass, voice_slow_seconds=2)
    hass.states.async_set(SAT, "idle", {"friendly_name": "Kitchen Assist satellite"})
    rt = entry.runtime_data
    now = dt_util.utcnow()
    for i in range(5):
        _add(debug, f"s{i}", answered(now - timedelta(minutes=10 - i), think=2.5))
    await _finish(hass)
    s = rt.voice_runs.summary()
    assert s["median_ms"] == 3100 and s["slow"] == 5 and s["slow_ms"] == 2000
    assert rt.voice_runs.issues()[0]["text"] == (
        "Replies on Kitchen usually start 3.1 s after you stop talking (the limit set is 2 s); "
        "the slowest part is working out the answer")


async def test_switched_off_or_in_guest_mode_nothing_is_kept(hass: HomeAssistant):
    debug = _debug(hass)
    entry = await _setup(hass, voice_run_health=False)
    rt = entry.runtime_data
    _add(debug, "x", answered(dt_util.utcnow()))
    await _finish(hass)
    assert not rt.voice_runs.runs and rt.voice_runs.summary() == {} and rt.voice_runs.issues() == []
    rt.options["voice_run_health"] = True
    _add(debug, "y", answered(dt_util.utcnow()))
    rt.speech.guest_mode = True
    await _finish(hass)
    assert not rt.voice_runs.runs
    rt.speech.guest_mode = False
    _add(debug, "z", answered(dt_util.utcnow()))
    await _finish(hass)
    assert [r["id"] for r in rt.voice_runs.runs] == ["z"]  # x and y happened while off: never counted later


async def test_kept_over_a_restart_without_counting_twice(hass: HomeAssistant, hass_storage):
    debug = _debug(hass)
    entry = await _setup(hass)
    _add(debug, "k1", answered(dt_util.utcnow()))
    await _finish(hass)
    runs = entry.runtime_data.voice_runs
    hass_storage[f"sentient.{entry.entry_id}.voice_runs"] = {"version": 1, "key": "x",
                                                            "data": {"runs": list(runs.runs)}}
    again = VoiceRuns(hass, entry.entry_id, lambda: {}, None)
    await again.async_load()
    assert [r["id"] for r in again.runs] == ["k1"]
    assert again.collect() == 0  # k1 is still in Home Assistant's debug view: not added again
    off = VoiceRuns(hass, entry.entry_id, lambda: {voice_runs.CONF_VOICE_RUN_HEALTH: False}, None)
    await off.async_load()
    await hass.async_block_till_done()
    assert not off.runs and f"sentient.{entry.entry_id}.voice_runs" not in hass_storage


async def test_debug_data_changing_shape_never_breaks_anything(hass: HomeAssistant):
    runs = VoiceRuns(hass, None, lambda: {}, None)
    hass.data["assist_pipeline"] = SimpleNamespace(pipeline_debug={"p": {"r": SimpleNamespace(events=[object()])}})
    assert runs.collect() == 0
    hass.data["assist_pipeline"] = object()
    assert runs.collect() == 0


def test_a_run_keeps_which_tools_the_answer_needed_and_how_often_the_ai_was_asked():
    start = dt_util.utcnow()
    events = answered(start, think=6.0)
    call = SimpleNamespace(tool_name="GetLiveContext", tool_args={"name": "secret"})
    extra = [{"chat_log_delta": {"role": "assistant"}},
             {"chat_log_delta": {"tool_calls": [call]}},
             {"chat_log_delta": {"role": "tool_result", "tool_name": "GetLiveContext", "tool_result": {"x": "secret"}}},
             {"chat_log_delta": {"role": "assistant"}},
             {"chat_log_delta": {"tool_calls": [{"tool_name": "sentient_history", "tool_args": {}}]}},
             {"chat_log_delta": {"role": "assistant", "content": "Done."}}]
    at = next(i for i, e in enumerate(events) if e["type"] == "intent-end")
    events[at:at] = [{"type": "intent-progress", "timestamp": start.isoformat(), "data": data} for data in extra]
    row = parse_run(events)
    assert row["tools"] == ["GetLiveContext", "sentient_history"]
    assert row["ai_rounds"] == 3
    assert "secret" not in str(row)


async def test_the_summary_lists_the_slow_and_unheard_runs(hass: HomeAssistant, hass_storage):
    entry = await _setup(hass)
    runs = entry.runtime_data.voice_runs
    now = dt_util.utcnow()
    slow = parse_run(answered(now - timedelta(minutes=2), think=6.0))
    quick = parse_run(answered(now - timedelta(minutes=3), think=0.5))
    unheard = parse_run(heard_nothing(now - timedelta(minutes=1)))
    runs.runs.extend([quick, slow, unheard])
    s = runs.summary()
    assert [(r["wait_ms"], r["think_ms"], r["tools"]) for r in s["slow_runs"]] == [(slow["wait_ms"], 6000, [])]
    assert [(r["listened_ms"], r["voice_activity_reported"]) for r in s["unheard_runs"]] == [(3400, True)]
    assert s["slow_runs"][0]["speaker"] and s["unheard_runs"][0]["time"] == unheard["time"]
    assert "slow_runs" not in runs.compact()  # the sensor stays small


async def test_compact_voice_summary_matches_full_today_without_rebuilding_week(hass: HomeAssistant, monkeypatch, freezer):
    freezer.move_to("2027-01-01T02:00:00+00:00")
    runs = VoiceRuns(hass, None, lambda: {}, None)
    now = dt_util.utcnow()
    for i in range(400):
        when = now - timedelta(minutes=20 * i)
        row = parse_run(heard_nothing(when) if i % 5 == 0 else answered(when, think=(i % 7) / 2))
        row["satellite"] = (SAT, "assist_satellite.hallway", None)[i % 3]
        runs.runs.appendleft(row)
    full = runs.summary()
    expected = {k: full[k] for k in ("runs", "no_words", "miss_evidence", "median_ms", "slow", "slow_ms", "slowest_stage")}
    expected["speakers"] = {k: {x: v[x] for x in ("runs", "no_words", "miss_evidence", "median_ms", "slow")}
                            for k, v in full["speakers"].items()}
    parsed = []
    original = dt_util.parse_datetime

    def counted(value):
        parsed.append(value)
        return original(value)

    monkeypatch.setattr(dt_util, "parse_datetime", counted)
    assert runs.compact() == expected
    assert not parsed  # the sensor never asks for day-by-day history
    week = runs.summary()["days"]
    assert week == full["days"]
    assert len(parsed) == len(runs.runs)  # the detailed view parses each timestamp once


async def test_overlapping_speaker_runs_keep_actual_start_order(hass: HomeAssistant):
    debug = _debug(hass)
    runs = VoiceRuns(hass, None, lambda: {}, None)
    now = dt_util.utcnow()
    # A quick request can finish before an older slow request on another speaker.
    older = answered(now - timedelta(seconds=20), think=21.0)
    older[0]["data"]["satellite_id"] = "assist_satellite.hallway"
    _add(debug, "older", older[:-1])
    _add(debug, "newer", answered(now - timedelta(seconds=8)))
    assert runs.collect() == 1
    _add(debug, "older", older)
    assert runs.collect() == 1
    assert [r["id"] for r in runs.runs] == ["older", "newer"]
    assert runs.collect() == 0


async def test_restored_voice_runs_repair_previous_out_of_order_history(hass: HomeAssistant, hass_storage):
    now = dt_util.utcnow()
    older = {**parse_run(heard_nothing(now - timedelta(seconds=10))), "id":"older"}
    newer = {**parse_run(heard_nothing(now - timedelta(seconds=5))), "id":"newer"}
    key = "sentient.test.voice_runs"
    hass_storage[key] = {"version":1, "key":key, "data":{"runs":[newer, older]}}
    runs = VoiceRuns(hass, "test", lambda: {}, None)
    await runs.async_load()
    assert [r["id"] for r in runs.runs] == ["older", "newer"]
    assert len(runs._seen) == 2


async def test_guest_transition_never_retains_unfinished_or_uncollected_guest_runs(hass: HomeAssistant, freezer):
    from custom_components.sentient.switch import set_guest_mode

    debug = _debug(hass)
    entry = await _setup(hass)
    runs = entry.runtime_data.voice_runs
    now = dt_util.utcnow()
    _add(debug, "ordinary", answered(now))
    await _finish(hass)
    _add(debug, "crossing-in", answered(now)[:-1])
    set_guest_mode(hass, entry, True)
    _add(debug, "completed-guest", answered(now, text="guest"))
    _add(debug, "crossing-out", answered(now)[:-1])
    set_guest_mode(hass, entry, False)
    _add(debug, "crossing-in", answered(now))
    _add(debug, "crossing-out", answered(now))
    _add(debug, "ordinary-after", answered(now))
    set_guest_mode(hass, entry, False)  # an unchanged mode must not discard a normal run
    await _finish(hass)
    assert [row["id"] for row in runs.runs] == ["ordinary", "ordinary-after"]
