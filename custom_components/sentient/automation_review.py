"""Review Home Assistant automation traces and edit Automations UI entries."""

from __future__ import annotations

from datetime import datetime
import os
import re

from homeassistant.config import AUTOMATION_CONFIG_PATH
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.util.file import write_utf8_file_atomic
from homeassistant.util.yaml import dump, load_yaml

from .skills import automation_editor_lock, automation_fingerprint

_FIELDS = {"alias", "description", "triggers", "conditions", "actions", "mode"}
_LEGACY = {"triggers": "trigger", "conditions": "condition", "actions": "action"}
_STEP = re.compile(r"(?:trigger|condition|action)(?:/(?:\d+|conditions|sequence|choose|default|then|else|repeat|parallel|if))*")
_PUBLIC_FIELDS = {"at", "below", "above", "entity_id", "trigger", "platform", "condition",
                  "service", "action", "event", "for", "state", "offset", "hours", "minutes", "seconds"}


def resolve(hass: HomeAssistant, name: str):
    name = name.strip().casefold()
    matches = [s for s in hass.states.async_all("automation") if name in (s.entity_id, s.name.casefold())]
    if len(matches) != 1:
        raise HomeAssistantError("Give the exact name or entity ID of one Home Assistant automation.")
    return matches[0]


def _load(path: str) -> list:
    if not os.path.isfile(path):
        return []
    rows = load_yaml(path)
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise HomeAssistantError("The Home Assistant automation editor file is not an automation list.")
    return rows


def _find(rows: list, item_id: str) -> dict | None:
    matches = [row for row in rows if isinstance(row, dict) and row.get("id") == item_id]
    return matches[0] if len(matches) == 1 else None


async def async_read(hass: HomeAssistant, item_id: str) -> dict | None:
    return await hass.async_add_executor_job(
        lambda: _find(_load(hass.config.path(AUTOMATION_CONFIG_PATH)), item_id)
    )


def _config_summary(config: dict) -> dict:
    """Describe trigger and action shapes without handing tool output secrets or templates."""
    def step(value):
        if isinstance(value, list):
            return [step(item) for item in value[:20]]
        if isinstance(value, dict):
            return {key: step(item) for key, item in value.items() if key in _PUBLIC_FIELDS}
        if isinstance(value, str) and "{{" not in value and "{%" not in value:
            return value[:140]
        if type(value) in (int, bool):
            return value
        if isinstance(value, float) and abs(value) < float("inf"):
            return value
        return None

    return {key: step(config.get(key, config.get(fallback))) for key, fallback in _LEGACY.items()} | {
        "mode": config.get("mode", "single"),
    }


def _trace_start(trace: dict):
    value = (trace.get("timestamp") or {}).get("start")
    return dt_util.as_utc(value).isoformat() if isinstance(value, datetime) else str(value or "")


async def async_review(hass: HomeAssistant, state) -> dict:
    result = {"entity": state.entity_id, "name": state.name, "state": state.state}
    item_id = state.attributes.get("id")
    if not item_id:
        return {**result, "note": "No automation ID is available for trace lookup."}
    config = await async_read(hass, item_id)
    result["editor_managed"] = bool(config is not None and "use_blueprint" not in config)
    if config is not None:
        result["configuration"] = _config_summary(config)

    from homeassistant.components.trace.const import DATA_TRACE
    from homeassistant.components.trace.util import async_get_trace, async_list_traces

    key = f"automation.{item_id}"
    traces = await async_list_traces(hass, "automation", key) if DATA_TRACE in hass.data else []
    if not traces:
        return {**result, "note": "Home Assistant has no retained trace for this automation."}
    latest = max(traces, key=_trace_start)
    try:
        trace = await async_get_trace(hass, key, latest["run_id"])
    except KeyError:
        return {**result, "note": "The most recent trace expired during lookup."}
    blocked = []
    for path, steps in (trace.get("trace") or {}).items():
        if path.startswith("condition/") and _STEP.fullmatch(path) and any(
            isinstance(step.get("result"), dict) and step["result"].get("result") is False for step in steps
        ):
            blocked.append(path)
    timestamp = _trace_start(trace)
    last_step = trace.get("last_step")
    result["last_run"] = {
        "started": timestamp,
        "state": trace.get("state"),
        "execution": trace.get("script_execution"),
        "last_step": last_step if isinstance(last_step, str) and _STEP.fullmatch(last_step) else None,
        "conditions_that_returned_false": blocked[:10],
        "error_recorded": bool(trace.get("error")),
    }
    return result


def candidate(old: dict, patch: dict) -> dict:
    if (not patch or not patch.keys() <= _FIELDS or "use_blueprint" in old
            or not all(type(patch[k]) is list for k in _LEGACY.keys() & patch.keys())
            or not all(isinstance(patch[k], str) for k in {"alias", "description", "mode"} & patch.keys())):
        raise HomeAssistantError("Give replacement values for named editor fields of a non-blueprint automation.")
    result = {k: v for k, v in old.items() if k != "id"}
    for key, legacy in _LEGACY.items():
        if legacy in result:
            result.setdefault(key, result.pop(legacy))
    result.update(patch)
    return result


async def async_remove(hass: HomeAssistant, item_id: str, before: str) -> None:
    """Take one out of the editor's file, only while it's still exactly as it was made."""
    await async_replace(hass, item_id, before, None)


async def async_replace(hass: HomeAssistant, item_id: str, before: str, replacement: dict | None) -> None:
    path = hass.config.path(AUTOMATION_CONFIG_PATH)

    def revision():
        stats = os.stat(path)
        return stats.st_ino, stats.st_size, stats.st_mtime_ns, stats.st_ctime_ns

    def replace() -> None:
        try:
            original = revision()
        except FileNotFoundError as err:
            raise HomeAssistantError("There is no automation editor file.") from err
        rows = _load(path)
        current = _find(rows, item_id)
        if current is None or automation_fingerprint(current) != before:
            raise HomeAssistantError("The automation changed since the preview. Review it and ask again.")
        if replacement is None:
            rows.remove(current)
        else:
            rows[rows.index(current)] = {"id": item_id, **replacement}
        yaml = dump(rows)
        if revision() != original:
            raise HomeAssistantError("The automation editor file changed during the edit. Try again.")
        write_utf8_file_atomic(path, yaml)

    async with automation_editor_lock(hass):
        await hass.async_add_executor_job(replace)
