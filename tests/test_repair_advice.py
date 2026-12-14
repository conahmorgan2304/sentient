"""A repair suggestion is evidence-based and strictly read-only."""
from types import SimpleNamespace
from unittest.mock import Mock

from custom_components.sentient.repair_advice import inspect


def test_suggests_only_with_current_signals():
    hass, report = Mock(), Mock(return_value="offline")
    hass.states.get.return_value = SimpleNamespace(state="unavailable")
    rt = SimpleNamespace(
        speech=SimpleNamespace(guest_mode=False), options={"ai_task_entity": "ai_task.private"},
        ai=SimpleNamespace(failing=True, last_error="secret"),
        security_events=SimpleNamespace(tracking=True, _unsub=None, _subscribing=None),
        frigate_health=SimpleNamespace(pipeline_availability=report),
    )
    findings = inspect(hass, rt)
    assert [row.code for row in findings] == ["background_task_unavailable", "camera_source_offline"]
    assert "secret" not in repr(findings) and "ai_task.private" not in repr(findings)
    hass.services.assert_not_called()
    assert hass.services.mock_calls == []

    rt.speech.guest_mode = True
    assert inspect(hass, rt) == ()
    assert report.call_count == 1


def test_waits_on_pending_subscribe_and_never_treats_no_events_as_a_fault():
    report = Mock(return_value="unknown")
    events = SimpleNamespace(tracking=True, _unsub=None, _subscribing=object(), items=[])
    rt = SimpleNamespace(options={}, ai=SimpleNamespace(failing=False),
                         security_events=events, frigate_health=SimpleNamespace(pipeline_availability=report))
    assert inspect(Mock(), rt) == ()
    events._subscribing = None
    assert [row.code for row in inspect(Mock(), rt)] == ["camera_event_feed_missing"]
    events._unsub = lambda: None
    assert inspect(Mock(), rt) == ()
    events.tracking = False
    report.return_value = "offline"
    assert inspect(Mock(), rt) == ()
