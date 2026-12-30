"""Explicit, time-independent, household-configured heating scenario phrases.

Rows use a single exact phrase, selected climate entity and Celsius target. Repeat a phrase
for several zones. This is deliberately not an inferred activity, AI tool or schedule.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from homeassistant.core import HomeAssistant

from .const import CONF_HEATING_ENTITIES, CONF_HEATING_SCENARIOS, CONF_HEATING_SCENARIO_TARGETS
from .heating_schedule import MIN_TEMP, MAX_TEMP
from .local_commands import Job
from .numeric import finite_float
from .temperature import to_ha

MAX_ROWS = 100
MAX_ZONES = 20
REFUSED = "I couldn't safely apply that heating scenario. No temperatures were changed."
CONFIRM_DIRECT = "That heating scenario needs confirmation. Please ask for the individual temperatures explicitly."
BUSY = "Please finish the current request before asking for that heating scenario."


def phrase_key(text: Any) -> str:
    """Exact phrase, allowing STT final period, case, spacing and curly apostrophes only."""
    if not isinstance(text, str) or len(text) > 200:
        return ""
    key = " ".join(unicodedata.normalize("NFKC", text).replace("’", "'").casefold().split())
    key = key.removesuffix(".").removesuffix("。")
    # No questions, compound sentences, general device commands or replies that
    # otherwise answer/close a conversation. Unsegmented CJK/Thai phrases are
    # allowed too, but single-character replies are not.
    from .sessions import COMMAND, INFORMATION, YES, NO, SIGN_OFF, CORRECTION
    from .focus import future_device_request

    continuous = re.search(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff]", key) and len(key) >= 3
    greeting = key in {"goodnight", "晚安", "早安", "잘자"}
    if ((len(key.split()) < 2 and not continuous and not greeting) or any(c in key for c in ".!?;:。！？；：")
            or "\n" in text or COMMAND.match(key) or INFORMATION.match(key) or YES.fullmatch(key)
            or NO.fullmatch(key) or SIGN_OFF.fullmatch(key) or CORRECTION.match(key)
            or future_device_request(key) or re.match(r"^(?:do not|don't|never|not|no|please|can|could|would|will)\b", key)
            or re.search(r"\b(?:all|every) (?:lights?|devices?|heaters?|thermostats?|switches?)\b", key)):
        return ""
    return key


def targets(options: dict, text: str) -> list[tuple[str, float]] | None:
    """None means no match; empty list means a matched but invalid scenario (fail closed)."""
    if not options.get(CONF_HEATING_SCENARIOS):
        return None
    key = phrase_key(text)
    rows = options.get(CONF_HEATING_SCENARIO_TARGETS)
    if not key or not isinstance(rows, list):
        return None
    relevant = [r for r in rows if isinstance(r, dict) and phrase_key(r.get("phrase")) == key]
    if not relevant:
        return None
    if len(rows) > MAX_ROWS or len(relevant) > MAX_ZONES:
        return []
    chosen = options.get(CONF_HEATING_ENTITIES)
    if not isinstance(chosen, (list, tuple)):
        return []
    out = []
    for r in relevant:
        eid = r.get("entity_id")
        value = finite_float(r.get("temperature"))
        if (set(r) != {"phrase", "entity_id", "temperature"} or not isinstance(eid, str)
                or not re.fullmatch(r"climate\.[a-z0-9_]+", eid)
                or eid not in chosen
                or any(e == eid for e, _ in out)
                or isinstance(r.get("temperature"), bool) or value is None
                or not MIN_TEMP <= value <= MAX_TEMP):
            return []
        out.append((eid, value))
    return out


def configuration_valid(options: dict) -> bool:
    """Check every row on save, including duplicates and missing selected zones."""
    rows = options.get(CONF_HEATING_SCENARIO_TARGETS) or []
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        return False
    if not rows:
        return not options.get(CONF_HEATING_SCENARIOS)
    if any(not isinstance(r, dict) or not phrase_key(r.get("phrase")) for r in rows):
        return False
    active = {**options, CONF_HEATING_SCENARIOS: True}
    return all(targets(active, row["phrase"]) for row in rows)


def safety_holds(rt: Any, rows: list[tuple[str, float]]) -> bool:
    """Respect existing open-window, holiday and active goal ownership."""
    holiday = getattr(rt, "holiday", None)
    if holiday is not None and holiday.active:
        return True
    for entity_id, _temp in rows:
        for feature in ("window_heat", "goal_plans"):
            owner = getattr(rt, feature, None)
            if owner is not None and owner.holding(entity_id):
                return True
    return False


def jobs(hass: HomeAssistant, options: dict, rows: list[tuple[str, float]]) -> list[Job]:
    """All-or-nothing preflight. Never change HVAC mode or select a thermostat implicitly."""
    todo = []
    for entity_id, celsius in rows:
        st = hass.states.get(entity_id)
        if st is None or st.state not in ("heat", "auto") or st.attributes.get("assumed_state"):
            return []
        if (st.attributes.get("hvac_action") in ("cooling", "drying")
                or (st.state == "auto" and any(mode in ("cool", "heat_cool", "dry") for mode in (st.attributes.get("hvac_modes") or [])))):
            return []
        temp = to_ha(hass, celsius)
        current = finite_float(st.attributes.get("temperature"))
        measured = finite_float(st.attributes.get("current_temperature"))
        low = finite_float(st.attributes.get("min_temp"))
        high = finite_float(st.attributes.get("max_temp"))
        if current is None or measured is None or low is None or high is None or not low <= temp <= high:
            return []
        # A configured household action under the same ceiling as ordinary instant
        # heating: the saved targets are the user's own choices, not an AI inference.
        # Guarded mode and ask-first labels are still checked by _must_ask.
        todo.append(Job(entity_id, "heating", {"entity_id": entity_id, "action": "set_temperature",
                        "temperature": temp}, temp, agreed=celsius <= 22))
    return todo
