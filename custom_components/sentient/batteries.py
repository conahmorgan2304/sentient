"""Read battery levels and replacement details reported to Home Assistant."""
from __future__ import annotations

import re

from homeassistant.helpers import device_registry as dr, entity_registry as er

from .entity_names import text_aliases
from .evidence import sensitive_reading
from .numeric import percentage

TYPE_QUESTION = re.compile(
    r"what (?:(?:type|kind|size) of )?batter(?:y|ies) (?:does|do) (?:the )?"
    r"(?P<name>[\w' .-]{2,70}?) (?:take|use|need)[?.!]*", re.I,
)
# Only explicitly current measurements. Questions about replacements, history or drain
# estimates remain with the existing evidence tools rather than guessing from one reading.
LEVEL_QUESTION = re.compile(
    r"(?:how much (?:battery|charge) (?:does|do) (?:the )?(?P<have>[\w' .-]{2,70}?) (?:have|has|got) left"
    r"|how much (?:battery|charge) (?:has|have) (?:the )?(?P<got>[\w' .-]{2,70}?) got(?: left)?"
    r"|how much battery (?:is left )?(?:on|in) (?:the )?(?P<on>[\w' .-]{2,70}?)"
    r"|what battery (?:level|percentage) (?:does|do) (?:the )?(?P<direct>[\w' .-]{2,70}?) (?:have|report)"
    r"|what(?:['’]s| is) (?:the )?battery(?: (?:level|percentage))? (?:of|on|for|in) (?:the )?(?P<of>[\w' .-]{2,70}?)"
    r"|what(?:['’]s| is) (?:the )?(?P<possessive>[\w' .-]{2,70}?)[’']s battery(?: (?:level|percentage))?)"
    r"(?: (?:right )?now)?[?.!]*", re.I,
)
LOW_QUESTION = re.compile(
    r"(?:(?:(?:are there|have we got|do we have) )?any (?:low batteries|batteries (?:running low|low))"
    r"|which (?:devices|sensors) have low batteries|which batteries (?:are low|are running low))"
    r"[?.!]*", re.I,
)
_UNSAFE_NAME = re.compile(r"\b(?:and|or|then|not|never|if|when|why|how|last|yesterday|earlier|before|after|tomorrow|today|every|all)\b", re.I)
_BATTERY_SUFFIX = re.compile(r"\s+battery(?:\+|\s+(?:level|type))?$", re.I)
UNVERIFIED = "I can't identify one authorised battery reading for that request."
NO_REPORTS = "I don't have any usable battery reports I can share."
_GENERIC = {"sensor", "battery", "batteries", "the", "s", "level", "how", "much", "left",
            "contact", "type", "kind", "size"}


def _words(text):
    text = re.sub(r"[_\-.]", " ", text.casefold())
    text = re.sub(r"\b(back|front)\s*(door)\b", r"\1\2", text)
    return set(re.findall(r"[^\W_]+", text)) - _GENERIC


def _name_text(value):
    """Home Assistant can expose internal markers in place of display names."""
    return value.strip() if isinstance(value, str) else ""


def _readings(hass, readable, *, name="", forecasts=(), exact=False):
    """Return (level/report pairs, exact match count), resolving scope before access."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    wanted = _words(name)
    if exact and not wanted:
        return [], 0
    estimates = {row["entity_id"]: row for row in forecasts}
    groups = {}
    for state in hass.states.async_all("sensor"):
        attrs = state.attributes
        has_level = attrs.get("device_class") == "battery"
        type_only = not has_level and isinstance(attrs.get("battery_type"), str)
        if not (has_level or type_only) or (not exact and not readable(state.entity_id)):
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
        # Battery reports are often event-driven; age alone does not prove
        # staleness. Assumed/restored values are not actual reported charge.
        level = (percentage(state.state, attrs.get("unit_of_measurement", "%"))
                 if has_level and not attrs.get("restored") and not attrs.get("assumed_state") else None)
        # Battery Notes can publish a companion Battery+ entity for the same
        # percentage sensor. Keep separate batteries on the same device distinct.
        key = (device.id, label.casefold()) if device and has_display_label else state.entity_id
        groups.setdefault(key, []).append((state, label, level, aliases, battery_notes))

    results = []
    matched_keys = set()
    for key, group in groups.items():
        words = set().union(*(_words(" ".join((state.entity_id, label, *aliases)))
                              for state, label, _, aliases, _ in group))
        if exact:
            # Compare a whole label or alias, not a subset of words stitched across
            # the entity id and device's aliases. Count hidden matches too (but
            # never disclose them) so one readable device is not mistaken for another.
            if not any(wanted == _words(candidate)
                       for state, label, _, aliases, _ in group
                       for candidate in (state.object_id, label, *aliases)):
                continue
            matched_keys.add(key)
            group = [row for row in group if readable(row[0].entity_id)]
            if not group:
                continue
        elif wanted and not wanted <= words:
            continue
        state, label, level, _, _ = min(group, key=lambda item: (item[2] is None, item[4]))
        report = {"name": label, "level": f"{round(level)}%" if level is not None else "unavailable"}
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
            if forecast.get("source_unverified"):
                report["drain_estimate_source_unverified"] = True
        results.append((level, report))
    if exact:
        # A registered battery without a current state still counts as a
        # possible match. Never silently choose a different battery just
        # because the other sensor is unavailable/hidden.
        for entry in entities.entities.values():
            if (entry.domain != "sensor" or hass.states.get(entry.entity_id) is not None
                    or "battery" not in (entry.device_class, entry.original_device_class)):
                continue
            device = devices.async_get(entry.device_id) if entry.device_id else None
            label = _BATTERY_SUFFIX.sub("", _name_text(entry.name or entry.original_name)).strip()
            aliases = text_aliases(hass, entry)
            if device:
                aliases.extend((device.name_by_user, device.name))
            labels = (entry.entity_id.split(".", 1)[1], label, *aliases)
            if any(wanted == _words(candidate) for candidate in labels if isinstance(candidate, str)):
                key = (device.id, label.casefold()) if device and label else entry.entity_id
                matched_keys.add(key)
        if len(matched_keys) != 1:
            return [], len(matched_keys)
    results.sort(key=lambda item: (item[0] is None, round(item[0]) if item[0] is not None else 0))
    return results, len(matched_keys)


def readings(hass, readable, *, name="", forecasts=()):
    """Return distinct battery reports, including metadata and unknown levels."""
    rows, _ = _readings(hass, readable, name=name, forecasts=forecasts)
    return [report for _, report in rows]


def permitted(hass, rt, readable, entity_id):
    """Battery diagnostics may be read beyond control exposure, never private or hidden."""
    state = hass.states.get(entity_id)
    if not readable(entity_id) or state is None:
        return False
    entry = er.async_get(hass).async_get(entity_id)
    if entry is not None and (entry.disabled_by or entry.hidden_by):
        return False
    device = dr.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    profiles = getattr(rt, "profiles", None)
    private = getattr(profiles, "for_area", None)
    if callable(private) and any((private(area) or {}).get("private") for area in
                                 (getattr(entry, "area_id", None), getattr(device, "area_id", None)) if area):
        return False
    labels = (entity_id, state.name, getattr(entry, "name", None), getattr(entry, "original_name", None),
              getattr(device, "name", None), getattr(device, "name_by_user", None), *text_aliases(hass, entry))
    return not any(sensitive_reading(_name_text(label).replace("_", " ")) for label in labels)


def answer_level(hass, rt, readable, match):
    """Speak only a single clearly grounded device's last reported charge."""
    name = next(value for value in match.groupdict().values() if value is not None)
    if _UNSAFE_NAME.search(name):
        return None
    reports, matches = _readings(hass, lambda eid: permitted(hass, rt, readable, eid), name=name, exact=True)
    if len(reports) != 1:
        return UNVERIFIED if matches else None
    _, row = reports[0]
    if row["level"] == "unavailable":
        return f"I don't have a usable battery reading for the {row['name']} right now."
    return f"The {row['name']} last reported {row['level']} battery."


def answer_low(hass, rt, readable, options):
    """Apply the user's low battery threshold to reported values, never inferred drain."""
    from .const import CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD
    from .numeric import finite_float

    threshold = finite_float(options.get(CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD))
    if threshold is None or not 0 <= threshold <= 100:
        return None

    rows, _ = _readings(hass, lambda eid: permitted(hass, rt, readable, eid))
    if not rows:
        return NO_REPORTS
    known = sum(level is not None for level, _ in rows)
    if not known:
        return "None of the battery reports I can read has a usable level right now."
    low = [(level, row) for level, row in rows if level is not None and level < threshold]
    if low:
        # Keep extra precision if rounding a reading would contradict the threshold.
        listed = "; ".join(f"{row['name']}, {row['level'] if round(level) < threshold else str(level) + '%'}"
                           for level, row in low[:6])
        more = f", and {len(low) - 6} more" if len(low) > 6 else ""
        text = f"Reported batteries below {threshold:g}%: {listed}{more}."
    else:
        text = f"No battery readings I can see are below {threshold:g}%."
    missing = len(rows) - known
    if missing:
        text += f" {missing} {'battery has' if missing == 1 else 'batteries have'} no usable reading."
    return text


def answer_type(hass, rt, readable, name):
    """A spoken answer for one explicitly identified replacement battery."""
    if _UNSAFE_NAME.search(name):
        return None
    pairs, matches = _readings(hass, lambda eid: permitted(hass, rt, readable, eid), name=name, exact=True)
    reports = [report for _, report in pairs]
    if matches and len(reports) != 1:
        return UNVERIFIED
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
