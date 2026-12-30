"""Diagnose observed Sentient faults; never perform a repair or run a probe."""
from __future__ import annotations

from dataclasses import dataclass

from .const import CONF_AI_TASK_ENTITY


@dataclass(frozen=True)
class Advice:
    code: str
    name: str
    detail: str
    next_check: str


def inspect(hass, rt) -> tuple[Advice, ...]:
    """Build a bounded report from current in-process signals, without exporting them.

    No raw exceptions, names, entity IDs, timestamps, snapshots or history leave
    this function. Empty history is never evidence of a fault or of no detections.
    """
    speech = getattr(rt, "speech", None)
    if getattr(speech, "guest_mode", False) is True:
        return ()
    findings = []
    ai = getattr(rt, "ai", None)
    if getattr(ai, "failing", False) is True:
        target = rt.options.get(CONF_AI_TASK_ENTITY)
        state = hass.states.get(target) if isinstance(target, str) and target else None
        if target and (state is None or state.state in ("unknown", "unavailable")):
            findings.append(Advice(
                "background_task_unavailable", "Background AI jobs",
                "Sentient recorded repeated background AI failures and the selected AI Task is not available.",
                "Check the selected AI Task integration, then test the same task in Home Assistant.",
            ))
        else:
            findings.append(Advice(
                "background_task_failed", "Background AI jobs",
                "Sentient recorded repeated background AI failures. The provider has not been tested here.",
                "Test the same AI Task in Home Assistant with a short instruction and no attachments.",
            ))
    events = getattr(rt, "security_events", None)
    health = getattr(rt, "frigate_health", None)
    # Both warnings are about Frigate. Without it, an old "offline" the broker kept would warn for ever (issue 542).
    frigate = hass.config_entries.async_entries("frigate", include_ignore=False, include_disabled=False)
    if getattr(events, "tracking", False) is True:
        # Distinguish a definite upstream report from missing information. With
        # no HA Frigate entry, require recent positive MQTT evidence from a
        # configured camera, not a retained availability claim (issue 542).
        if frigate:
            availability = health.pipeline_availability() if health is not None else "unknown"
        elif not hass.config_entries.async_entries("frigate"):
            mqtt_only = getattr(health, "mqtt_only_availability", None)
            availability = mqtt_only() if callable(mqtt_only) else None
        else:
            availability = None  # explicitly disabled/ignored Frigate is not MQTT-only
        if availability in ("offline", "stopped"):
            findings.append(Advice(
                "camera_source_offline", "Camera history",
                "Frigate reported that its camera pipeline is offline or stopped.",
                "Check Frigate first. Once it is back, retry the same camera-history question.",
            ))
        elif availability is not None and getattr(events, "_unsub", None) is None and getattr(events, "_subscribing", None) is None:
            findings.append(Advice(
                "camera_event_feed_missing", "Camera history",
                "Sentient is not listening for new camera events. Direct historical lookups may still work.",
                "Check the MQTT connection and retry the original history question before changing camera settings.",
            ))
    return tuple(findings)
