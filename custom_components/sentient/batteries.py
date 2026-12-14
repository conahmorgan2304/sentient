"""Read battery levels and replacement details reported to Home Assistant."""
from __future__ import annotations

import re

from homeassistant.helpers import device_registry as dr, entity_registry as er

from .numeric import percentage
from .entity_names import text_aliases

TYPE_QUESTION = re.compile(
    r"what (?:(?:type|kind|size) of )?batter(?:y|ies) (?:does|do) (?:the )?"
    r"(?P<name>[\w' .-]{2,70}?) (?:take|use|need)[?.!]*", re.I,
)
_BATTERY_SUFFIX = re.compile(r"\s+battery(?:\+|\s+(?:level|type))?$", re.I)
_GENERIC = {"sensor", "battery", "batteries", "the", "s", "level", "how", "much", "left",
            "contact", "type", "kind", "size"}


def _words(text):
    text = re.sub(r"[_\-.]", " ", text.casefold())
    text = re.sub(r"\b(back|front)\s*(door)\b", r"\1\2", text)
    return set(re.findall(r"[^\W_]+", text)) - _GENERIC


def _name_text(value):
    """Home Assistant can expose internal markers in place of display names."""
    return value.strip() if isinstance(value, str) else ""


def readings(hass, readable, *, name="", forecasts=()):
    """Return distinct battery reports, including metadata and unknown levels."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    wanted = _words(name)
    estimates = {row["entity_id"]: row for row in forecasts}
    groups = {}
    for state in hass.states.async_all("sensor"):
        attrs = state.attributes
        has_level = attrs.get("device_class") == "battery"
        type_only = not has_level and isinstance(attrs.get("battery_type"), str)
        if not (has_level or type_only) or not readable(state.entity_id):
            continue
        entry = entities.async_get(state.entity_id)
        battery_notes = bool(entry and entry.platform == "battery_notes")
        if type_only and not battery_notes:
            continue
        label = _BATTERY_SUFFIX.sub("", _name_text(state.name)).strip()
        has_display_label = bool(label)
        if not has_display_label:
            label = _BATTERY_SUFFIX.sub("", state.object_id.replace("_", " ")).strip() or state.entity_id
        device = devices.async_get(entry.device_id) if entry and entry.device_id else None
        candidates = text_aliases(hass, entry)
        if device:
            candidates.extend((device.name_by_user, device.name))
        aliases = [alias for candidate in candidates if (alias := _name_text(candidate))]
        raw_level = percentage(state.state, attrs.get("unit_of_measurement", "%")) if has_level else None
        level = round(raw_level) if raw_level is not None else None
        # Battery Notes can publish a companion Battery+ entity for the same
        # percentage sensor. Keep separate batteries on the same device distinct.
        key = (device.id, label.casefold()) if device and has_display_label else state.entity_id
        groups.setdefault(key, []).append((state, label, level, aliases, battery_notes))

    results = []
    for group in groups.values():
        words = set().union(*(_words(" ".join((state.entity_id, label, *aliases)))
                              for state, label, _, aliases, _ in group))
        if wanted and not wanted <= words:
            continue
        state, label, level, _, _ = min(group, key=lambda item: (item[2] is None, item[4]))
        report = {"name": label, "level": f"{level}%" if level is not None else "unavailable"}
        for sensor, _, _, _, _ in group:
            replaced = sensor.attributes.get("battery_last_replaced")
            if "last_replaced" not in report and isinstance(replaced, str) and replaced:
                report["last_replaced"] = replaced[:40]
            kind = sensor.attributes.get("battery_type")
            if ("battery_type" not in report and isinstance(kind, str) and kind.strip()
                    and kind.strip().casefold() not in {"unknown", "unavailable"}):
                report["battery_type"] = kind.strip()[:60]
                quantity = sensor.attributes.get("battery_quantity")
                if type(quantity) is int and 1 <= quantity <= 100:
                    report["battery_quantity"] = quantity
        if level is not None and (forecast := estimates.get(state.entity_id)):
            report["lasts"] = forecast["text"].split(": ", 1)[-1]
        results.append((level, report))
    results.sort(key=lambda item: (item[0] is None, item[0] or 0))
    return [report for _, report in results]


def answer_type(hass, readable, name):
    """A spoken answer for the explicit device replacement-battery question."""
    reports = readings(hass, readable, name=name)
    if len(reports) > 1:
        return "Which device do you mean? " + ", ".join(row["name"] for row in reports[:4]) + "."
    if not reports or not (kind := reports[0].get("battery_type")):
        return "I don't have a replacement battery type recorded for that device."
    row = reports[0]
    quantity = row.get("battery_quantity")
    size = kind
    if quantity == 1:
        size = f"one {kind} battery"
    elif quantity:
        size = f"{quantity} {kind} batteries"
    return f"Home Assistant lists {size} for the {row['name']}."
