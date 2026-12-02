"""Cognitive Coordinator 2.0 shadow-mode contracts.

These tests protect the permission boundary: no HA service calls, speaker
tracking, automatic retries or changes to authoritative alert decisions.
"""
from datetime import datetime, timedelta, timezone

import pytest

from custom_components.sentient.cognitive_coordinator import (
    MAX_TRACKED,
    CognitiveCoordinator,
    investigate,
    review_outcome,
)
from custom_components.sentient.incident_reasoning import assess_incident


NOW = datetime(2026, 11, 12, 20, 0, tzinfo=timezone.utc)


def _episode(incident_id="event-1", end=None, level=0):
    return {"id": incident_id, "end": (end or NOW).isoformat(), "alert_level": level,
            "evidence": [
                {"kind": "contact", "status": "observed", "source": "binary_sensor.gate"},
                {"kind": "detection", "status": "observed", "source": "camera.garden"},
            ]}


def test_shadow_investigation_never_confirms_route_or_identity():
    item = _episode()
    assessment = assess_incident(item)
    result = investigate(item, assessment, baseline_stage="investigating", now=NOW)
    assert result["stage"] == "investigating"
    assert result["agrees"] is True
    assert result["authoritative"] is False
    assert result["route_confirmed"] is False
    assert result["identity_confirmed"] is False
    assert result["decision"]["ai_used"] is False


def test_shadow_preserves_high_priority_alert_even_if_evidence_unsettled():
    item = _episode(level=2)
    item["evidence"] = [{"kind": "detection", "status": "unknown", "source": "camera.gate"}]
    result = investigate(item, assess_incident(item), baseline_stage="concerning", now=NOW)
    assert result["stage"] == "concerning"
    assert "some_evidence_unsettled" in result["uncertainty"]


def test_coordinator_counts_only_new_or_changed_incident_assessments():
    item = _episode()
    assessment = assess_incident(item)
    core = CognitiveCoordinator()
    core.incident(item, assessment, "observed", now=NOW)
    core.incident(item, assessment, "observed", now=NOW)
    assert core.summary()["incidents_compared"] == 1
    item["evidence"].append({"kind": "alert", "status": "inferred", "source": "camera.garden"})
    core.incident(item, assess_incident(item), "investigating", now=NOW)
    assert core.summary()["incidents_compared"] == 2
    assert core.summary()["autonomous_actions"] == 0


def test_shadow_metrics_remain_bounded_and_store_no_identifying_evidence():
    core = CognitiveCoordinator()
    for i in range(MAX_TRACKED + 20):
        item = _episode(f"event-{i}")
        core.incident(item, assess_incident(item), "observed", now=NOW)
    assert len(core._seen) <= MAX_TRACKED
    assert len(core._recent) <= MAX_TRACKED
    assert core.summary()["incidents_compared"] == MAX_TRACKED + 20


def test_outcome_learning_is_read_only_and_requires_verified_results():
    core = CognitiveCoordinator()
    good = core.outcome({"assessment": {"state": "reported_complete"}})
    pending = core.outcome({"assessment": {"state": "unverified"}})
    assert good["lesson"] == "reported_success"
    assert pending["lesson"] == "needs_verification"
    assert good["physical_completion_confirmed"] is False
    assert not pending["retry_authorised"]
    assert core.summary()["reported_successes"] == 1
    assert core.summary()["outcomes_needing_verification"] == 1


def test_naive_now_is_rejected_instead_of_guessing_timezone():
    item = _episode()
    with pytest.raises(ValueError):
        investigate(item, assess_incident(item), baseline_stage="observed", now=datetime(2026, 11, 12, 20, 0))


def test_new_conversation_subject_discards_prior_investigation():
    from custom_components.sentient.sessions import Sessions
    from tests.test_voice_sessions_control import request

    sessions = Sessions({"conversation_sessions": True, "conversation_cues": True})
    session = sessions.get(request("Why did the gate alert?"))
    sessions.begin(session, "Why did the gate alert?")
    session.active = True
    session.investigation = {
        "subject": "gate", "findings": ["old camera evidence"],
        "next_question": "Was someone in the garden?",
    }
    sessions.begin(session, "On another note, what is the weather?")
    assert session.investigation is None


def test_short_followup_keeps_same_session_investigation_without_reopening_microphone():
    from custom_components.sentient.sessions import Sessions
    from tests.test_voice_sessions_control import request

    sessions = Sessions({"conversation_sessions": True, "conversation_cues": True})
    session = sessions.get(request("Why did the gate alert?"))
    sessions.begin(session, "Why did the gate alert?")
    session.investigation = {"subject": "gate", "findings": [], "next_question": "What happened next?"}
    sessions.begin(session, "What happened next?")
    assert session.investigation["subject"] == "gate"
    assert not session.waiting  # a new turn alone must never re-open an Assist mic


def test_multi_step_progress_never_resends_failed_or_unverified_actions():
    from custom_components.sentient.cognitive_coordinator import task_progress

    report = task_progress({"actions": [
        {"entity_id": "light.kitchen", "status": "verified"},
        {"entity_id": "switch.hall", "status": "failed"},
        {"entity_id": "lock.front", "status": "not_started"},
    ]})
    assert report["steps"] == 3
    assert report["reported_complete"] == 1
    assert report["failed"] == 1
    assert report["not_started"] == 1
    assert report["state"] == "partial_or_failed"
    assert report["can_continue_automatically"] is False
    assert report["requires_fresh_state_check"] is True
    assert "no_automatic_retry" in report["decision"]["reasons"]


def test_incident_collection_preserves_legacy_stage_and_counts_one_shadow_revision(hass):
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.incidents import Incidents

    incidents = Incidents(hass, "cognitive-shadow", {"security_incidents": True, "cognitive_shadow": True})
    now = dt_util.utcnow()
    incidents.items = [{
        "id": "gate-event", "start": now.isoformat(), "end": now.isoformat(),
        "sources": ["binary_sensor.gate", "camera.garden"], "alert_level": 1,
        "evidence": [
            {"source": "binary_sensor.gate", "kind": "contact", "status": "observed",
             "text": "Gate open", "time": now.isoformat()},
            {"source": "camera.garden", "kind": "detection", "status": "observed",
             "text": "Person reported", "time": now.isoformat()},
        ],
    }]
    first = incidents.recent()[0]
    assert first["stage"] == "investigating"  # existing algorithm is authoritative
    assert first["cognitive_shadow"]["authoritative"] is False
    assert incidents.cognitive.summary()["incidents_compared"] == 1
    incidents.recent()
    assert incidents.cognitive.summary()["incidents_compared"] == 1


def test_delayed_verification_revises_one_batch_instead_of_double_counting():
    core = CognitiveCoordinator()
    result = {"recorded_at": "2026-11-12T20:00:01+00:00",
              "assessment": {"state": "unverified"},
              "actions": [{"entity_id": "switch.kettle", "status": "attempted"}]}
    core.outcome(result)
    core.outcome(result)
    assert core.summary()["outcomes_needing_verification"] == 1
    result["assessment"] = {"state": "reported_complete"}
    result["actions"][0]["status"] = "verified"
    core.outcome(result)
    assert core.summary()["outcomes_needing_verification"] == 0
    assert core.summary()["reported_successes"] == 1
    assert core.summary()["reported_completion_rate"] is None  # 10 samples needed


def test_shadow_comparison_sees_corrected_status_without_event_count_change():
    item = _episode()
    core = CognitiveCoordinator()
    core.incident(item, assess_incident(item), "investigating", now=NOW)
    assert core.summary()["incidents_compared"] == 1
    item["evidence"][1]["status"] = "unknown"
    core.incident(item, assess_incident(item), "investigating", now=NOW)
    assert core.summary()["incidents_compared"] == 2


def test_shadow_exposes_bounded_latency_measurement_without_service_calls():
    core = CognitiveCoordinator()
    episode = _episode()
    core.incident(episode, assess_incident(episode), "investigating", now=NOW)
    status = core.summary()
    assert status["evaluations"] == 1
    assert status["mean_evaluation_ms"] >= 0
    assert status["slowest_evaluation_ms"] >= 0
    assert status["autonomous_actions"] == 0


def test_shadow_incident_metrics_do_not_retain_original_incident_ids():
    core = CognitiveCoordinator()
    episode = _episode("private-person-location-record")
    core.incident(episode, assess_incident(episode), "observed", now=NOW)
    assert "private-person-location-record" not in core._seen
    assert "private-person-location-record" not in core._recent
    assert list(core._seen) == list(core._recent)
    assert all(len(key) == 32 for key in core._seen)


def test_shadow_comparison_notices_evidence_kind_change_with_same_counts():
    core = CognitiveCoordinator()
    item = _episode("revision-1")
    core.incident(item, assess_incident(item), "observed", now=NOW)
    item["evidence"][1]["kind"] = "event"
    core.incident(item, assess_incident(item), "observed", now=NOW)
    assert core.summary()["incidents_compared"] == 2
    core.incident(item, assess_incident(item), "observed", now=NOW)
    assert core.summary()["incidents_compared"] == 2


def test_shadow_agreement_uses_latest_incident_stage_not_noisy_revision_count():
    core = CognitiveCoordinator()
    for index in range(10):
        episode = _episode(f"anonymous-{index}")
        core.incident(episode, assess_incident(episode), "observed", now=NOW)
    metrics = core.summary()
    assert metrics["tracked_incidents"] == 10
    assert metrics["latest_stage_agreement_rate"] is not None
    first = _episode("anonymous-0")
    for _ in range(20):
        first["evidence"].append({"source": "camera.gate", "kind": "event", "status": "inferred"})
        core.incident(first, assess_incident(first), "observed", now=NOW)
    assert core.summary()["tracked_incidents"] == 10
    assert core.summary()["latest_stage_agreement_rate"] == metrics["latest_stage_agreement_rate"]


def test_a_household_episode_agrees_with_the_existing_stage():
    item = _episode()
    item["evidence"].append({"kind": "alert", "status": "inferred", "source": "camera.garden",
                             "text": "Probably someone from the house"})
    result = investigate(item, assess_incident(item), baseline_stage="likely household", now=NOW)
    assert result["stage"] == "likely household" and result["agrees"] is True


def test_switched_off_nothing_is_compared_and_switching_off_starts_the_counts_again(hass):
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.incidents import Incidents

    incidents = Incidents(hass, "cognitive-off", {"security_incidents": True})
    now = dt_util.utcnow()
    incidents.items = [{"id": "x", "start": now.isoformat(), "end": now.isoformat(), "sources": ["camera.garden"],
                        "alert_level": 0, "evidence": [{"source": "camera.garden", "kind": "detection",
                                                        "status": "observed", "text": "Person", "time": now.isoformat()}]}]
    assert "cognitive_shadow" not in incidents.recent()[0]
    assert incidents.cognitive.summary()["evaluations"] == 0
    incidents.configure({"security_incidents": True, "cognitive_shadow": True})
    incidents.recent()
    assert incidents.cognitive.summary()["evaluations"] == 1
    incidents.configure({"security_incidents": True})
    assert incidents.cognitive.summary()["evaluations"] == 0


async def test_the_voice_is_told_nothing_new(hass):
    """The comparison is for testing: the house context the voice reads has no shadow or quality block."""
    import inspect
    from custom_components.sentient import house_context

    source = inspect.getsource(house_context)
    assert "cognitive_quality" not in source and "cognitive_coordinator" not in source


def test_cognitive_toggle_keeps_shared_control_reference_and_resets_both_counters(hass):
    """Control and Mind must share one coordinator across option changes."""
    from custom_components.sentient.control import Control
    from custom_components.sentient.incidents import Incidents

    enabled = {"security_incidents": True, "cognitive_shadow": True}
    incidents = Incidents(hass, "cognitive-shared", enabled)
    control = Control(hass, enabled, None)
    control.cognitive = incidents.cognitive
    shared = incidents.cognitive

    episode = _episode("toggle-shared")
    shared.incident(episode, assess_incident(episode), "observed", now=NOW)
    shared.outcome({"recorded_at": "toggle-action", "assessment": {"state": "reported_complete"},
                    "actions": [{"entity_id": "light.hall", "status": "verified"}]})
    assert shared.summary()["incidents_compared"] == 1
    assert shared.summary()["reported_successes"] == 1

    disabled = {"security_incidents": True, "cognitive_shadow": False}
    incidents.configure(disabled)
    control.options = disabled
    assert incidents.cognitive is shared
    assert control.cognitive is shared
    assert shared.summary()["incidents_compared"] == 0
    assert shared.summary()["reported_successes"] == 0

    incidents.configure(enabled)
    control.options = enabled
    assert incidents.cognitive is control.cognitive is shared
    shared.incident(episode, assess_incident(episode), "observed", now=NOW)
    shared.outcome({"recorded_at": "new-action", "assessment": {"state": "reported_complete"},
                    "actions": [{"entity_id": "light.hall", "status": "verified"}]})
    assert incidents.cognitive.summary()["incidents_compared"] == 1
    assert incidents.cognitive.summary()["reported_successes"] == 1

    # Disabling the required incidents subsystem must also reset the shared state.
    incidents.configure({"security_incidents": False, "cognitive_shadow": True})
    assert control.cognitive is incidents.cognitive is shared
    assert shared.summary()["incidents_compared"] == 0
    assert shared.summary()["reported_successes"] == 0


def test_someone_who_just_came_home_is_judged_household():
    """19 Nov: the core agreed on 0 of 21 incidents marked "that was us": nothing it saw said who it was."""
    came_home = {**_episode(), "household_signals": ["Conah arrived home 2 min before"]}
    result = investigate(came_home, assess_incident(came_home), baseline_stage="investigating", now=NOW)
    assert result["stage"] == "likely household" and result["household_signals"]
    assert result["identity_confirmed"] is False and result["authoritative"] is False
    assert investigate({**_episode(level=3), "household_signals": ["face recognised as Conah at the gate"]},
                       {}, baseline_stage="concerning", now=NOW)["stage"] == "concerning"  # never loitering
    assert investigate(_episode(), assess_incident(_episode()), baseline_stage="investigating",
                       now=NOW)["stage"] != "likely household"  # a gate and a camera alone say nothing about who


def test_household_signals_come_from_arrivals_and_named_faces(hass):
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util
    from custom_components.sentient.incidents import household_signals

    hass.states.async_set("person.conah", "home", {"friendly_name": "Conah"})
    hass.states.async_set("person.kayleigh", "not_home", {"friendly_name": "Kayleigh"})
    now = dt_util.utcnow() + timedelta(minutes=2)
    faces = SimpleNamespace(seen={"kayleigh": {"camera": "Gate", "time": now.isoformat()},
                                  "nan": {"camera": "Gate", "time": now.isoformat()}})  # a visitor: not household
    found = household_signals(hass, now, faces)
    assert found == ["Conah arrived home 2 min before", "face recognised as Kayleigh at the gate"]
    assert household_signals(hass, now + timedelta(minutes=10), None) == []  # came home a while ago: not evidence


async def test_leaving_home_just_after_marks_the_incident(hass):
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.incidents import Incidents

    incidents = Incidents(hass, "left-home", {"security_incidents": True, "cognitive_shadow": True})
    await incidents.async_start()
    hass.states.async_set("person.conah", "home", {"friendly_name": "Conah"})
    end = dt_util.utcnow() - timedelta(minutes=2)
    incidents.items = [{"id": "gate", "start": end.isoformat(), "end": end.isoformat(), "sources": ["camera.gate"],
                        "alert_level": 0, "evidence": [{"source": "camera.gate", "kind": "detection",
                                                        "status": "observed", "text": "Person reported",
                                                        "time": end.isoformat()}]}]
    hass.states.async_set("person.conah", "not_home", {"friendly_name": "Conah"})
    await hass.async_block_till_done()
    item = incidents.items[0]
    assert item["household_signals"] == ["Conah left home 2 min after"]
    assert item["decision_snapshot"]["core"] == "likely household"
    assert item["decision_snapshot"]["legacy"] != "likely household"  # the rules' stage is unchanged
    incidents.async_stop()


def test_concerning_shadow_stage_is_preserved_with_a_household_signal():
    item = {**_episode(level=2), "household_signals": ["Someone arrived home 2 min before"]}
    decision = investigate(item, assess_incident(item), baseline_stage="concerning", now=NOW)
    assert decision["stage"] == "concerning"
    assert not decision["identity_confirmed"]


@pytest.mark.parametrize(("source", "expected"), [("camera.gate", True), ("camera.shed", False)])
def test_face_signal_matches_the_incident_camera(hass, source, expected):
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.sentient.incidents import Incidents

    incidents = Incidents(hass, "faces-in-incident", {"security_incidents": True, "cognitive_shadow": True})
    hass.states.async_set("person.alex", "not_home", {"friendly_name": "Alex"})
    incidents.faces = SimpleNamespace(seen={"Alex": {"camera": "Gate", "time": dt_util.utcnow().isoformat()}})
    item = incidents.add(source, "Person reported", "detection")
    decision = investigate(item, assess_incident(item), baseline_stage="observed")
    assert (decision["stage"] == "likely household") is expected
    assert not decision["identity_confirmed"]
