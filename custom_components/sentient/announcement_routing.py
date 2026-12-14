"""Confirmed room exclusions and read-only replay of named announcement routes."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import time, timedelta
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_CRITICAL_EXTRA
from .presence import area_of

HISTORY_DAYS = 14

# Only recognisable, noncritical inputs qualify, even with the announcement's opt-in.
_NONCRITICAL = {
    "binary_sensor": {"door", "garage_door", "opening", "motion", "occupancy", "presence", "window"},
    "event": {"doorbell"},
}
_REQUESTS = (
    ("exclude", re.compile(r"(?:please )?(?:don['’]t|do not|never) announce (.+?) (?:in|on) (.+)", re.I)),
    ("undo", re.compile(r"(?:please )?(?:undo (?:the )?room exclusion for (.+?)|restore (.+?) announcement) in (.+)", re.I)),
    ("preview", re.compile(r"(?:please )?(?:preview|replay) (.+?) (?:without|excluding) (.+)", re.I)),
    ("why", re.compile(r"why (?:wasn['’]t|was not) (.+?) announced in (.+)", re.I)),
)


_TIMED_PREVIEW = re.compile(
    r"(?:please )?(?:preview|replay) (.+?) (?:without|excluding) (.+?) from (\d{2}:\d{2}) to (\d{2}:\d{2})"
    r"(?: (?:last week|in the (?:last|past) seven days))?", re.I,
)
TIMED_PREVIEW_DAYS = 7


def timed_request(text: str) -> tuple[str, str, str, str] | None:
    match = _TIMED_PREVIEW.fullmatch(" ".join(text.split()).rstrip(".?!"))
    return match.groups() if match else None


def timed_preview(rows, item_id: str, area_id: str, start: str, end: str, *, now=None) -> dict:
    """Compare exact retained candidates by local clock time, not inferred delivery."""
    from .speech import in_quiet_hours

    if not all(re.fullmatch(r"[0-9]{2}:[0-9]{2}", value) for value in (start, end)):
        raise ValueError("Use start and end times like 21:00 and 07:00.")
    try:
        starts, ends = time.fromisoformat(start), time.fromisoformat(end)
    except ValueError as err:
        raise ValueError("Use valid start and end times in 24-hour format.") from err
    if starts == ends:
        raise ValueError("Choose different start and end times.")
    now = now or dt_util.utcnow()
    cutoff = now - timedelta(days=TIMED_PREVIEW_DAYS)
    first = None
    recorded = uncertain = 0
    affected = []
    for row in rows:
        at = dt_util.parse_datetime(row.get("time") or "")
        if at is None or at.tzinfo is None or at > now:
            continue
        if first is None or at < first:
            first = at
        if at < cutoff or not in_quiet_hours(local := dt_util.as_local(at), starts, ends):
            continue
        evidence = row.get("announcement_route")
        if not isinstance(evidence, dict) or evidence.get("id") != item_id:
            continue
        areas = evidence.get("areas")
        recorded += 1
        if isinstance(areas, list) and area_id in areas:
            affected.append(local.isoformat())
        elif not areas or not isinstance(areas, list) or None in areas:
            uncertain += 1
    return {"days": TIMED_PREVIEW_DAYS, "recorded": recorded, "affected": len(affected),
            "uncertain": uncertain, "occurrences": affected, "playback_verified": False,
            "oldest_retained": dt_util.as_local(first).isoformat() if first else None,
            "covers_window_start": bool(first is not None and first <= cutoff),
            "coverage_note": "Only retained speaker selections count. Missing records do not prove nothing happened."}


def request(text: str) -> tuple[str, str, str] | None:
    text = " ".join(text.split()).rstrip(".?!")
    for operation, pattern in _REQUESTS:
        if match := pattern.fullmatch(text):
            if operation == "undo":
                return operation, match[1] or match[2], match[3]
            return operation, match[1], match[2]
    return None


def _name(value: str) -> str:
    return " ".join(value.casefold().split()).removeprefix("the ")


def eligible(hass: HomeAssistant, item: dict, options: dict) -> bool:
    if (item.get("room_exclusions_enabled") is not True or not item.get("enabled", True)
            or item.get("through_quiet", True) or item.get("event_type") or not item.get("entity")):
        return False
    protected = options.get(CONF_CRITICAL_EXTRA) or ()
    for entity_id in [item["entity"], *(item.get("also_entities") or [])]:
        if entity_id in protected:
            return False
        state = hass.states.get(entity_id)
        if state is None or state.attributes.get("device_class") not in _NONCRITICAL.get(state.domain, ()):
            return False
    return True


def speaker_area(hass: HomeAssistant, entity_id: str) -> str | None:
    """Only use individual speaker destinations whose area is known."""
    state = hass.states.get(entity_id)
    if state is None or state.domain not in ("assist_satellite", "media_player"):
        return None
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None or entry.platform in ("group", "universal"):
        return None
    if state.domain == "media_player":
        if state.attributes.get("entity_id") or state.attributes.get("group_members"):
            return None
        if any(entity_id in (player.attributes.get("group_members") or ())
               for player in hass.states.async_all("media_player") if player.entity_id != entity_id):
            return None
    area = area_of(hass, entity_id)
    return area if area and ar.async_get(hass).async_get_area(area) is not None else None


@dataclass(frozen=True)
class Change:
    operation: str
    item_id: str
    area_id: str
    area_name: str
    configuration: dict[str, Any]

    @property
    def name(self) -> str:
        return self.configuration["name"]


def _configuration(item: dict) -> dict:
    # A normal firing updates "last". Editing the announcement itself invalidates a read-back.
    return deepcopy({key: value for key, value in item.items() if key != "last"})


def resolve(hass: HomeAssistant, items, options: dict, operation: str, what: str, room: str) -> Change:
    name = _name(what)
    matches = [item for item in items.items.values()
               if name in {_name(item["name"]), str(item["id"]).casefold()}]
    if len(matches) != 1:
        raise ValueError("Name one matching announcement using its exact name in Settings.")
    item = matches[0]
    if not eligible(hass, item, options):
        raise ValueError("Room exclusions are available only for opted-in, non-urgent announcements with known doorbell or sensor triggers.")
    room = _name(room)
    areas = [area for area in ar.async_get(hass).async_list_areas()
             if room in {_name(value) for value in (area.id, area.name, *area.aliases)}]
    if len(areas) != 1:
        raise ValueError("Name one matching Home Assistant area using its exact name.")
    return Change(operation, item["id"], areas[0].id, areas[0].name, _configuration(item))


def exclusions(item: dict) -> set[str]:
    values = item.get("room_exclusions")
    return {value for value in values if isinstance(value, str)} if isinstance(values, list) else set()


async def commit(hass: HomeAssistant, items, options: dict, change: Change, still_confirmed) -> bool:
    async with items.write_lock:
        item = items.items.get(change.item_id)
        area = ar.async_get(hass).async_get_area(change.area_id)
        if (not still_confirmed() or item is None or not eligible(hass, item, options)
                or _configuration(item) != change.configuration or area is None or area.name != change.area_name):
            raise ValueError("That confirmation expired or the announcement or area changed. Please ask again.")
        previous = exclusions(item)
        revised = (previous | {change.area_id} if change.operation == "exclude" else previous - {change.area_id})
        if revised == previous:
            return False
        await items.async_commit(lambda: items.update(change.item_id, room_exclusions=sorted(revised)))
        return True


def preview(rows, item_id: str, area_id: str, now=None) -> tuple[int, int, int]:
    """Apply an area exclusion to recorded candidate routes. Never read live states or dispatch."""
    cutoff = (now or dt_util.utcnow()) - timedelta(days=HISTORY_DAYS)
    seen = affected = uncertain = 0
    for row in rows:
        evidence = row.get("announcement_route")
        if not evidence or evidence.get("id") != item_id:
            continue
        at = dt_util.parse_datetime(row.get("time", ""))
        if at is None or at < cutoff:
            continue
        areas = evidence["areas"]
        seen += 1
        affected += int(area_id in areas)
        uncertain += int(None in areas)
    return seen, affected, uncertain


def listing(hass: HomeAssistant, items, options: dict) -> list[dict[str, Any]]:
    """Active rules for the administrator's Mind page."""
    areas = ar.async_get(hass)
    return [{"announcement": item["name"], "areas": [
                area.name for area_id in sorted(exclusions(item))
                if (area := areas.async_get_area(area_id)) is not None]}
            for item in items.items.values() if eligible(hass, item, options) and exclusions(item)]
