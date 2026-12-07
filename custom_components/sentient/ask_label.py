"""Ask first, by label: a Home Assistant label on a device's entity makes Sentient ask "shall I?" before acting on it.

Optional (Settings → Voice: "Ask first for labelled devices", off by default). The label's name is a setting too
(default "Sentient: ask first"); add it to any entity in Home Assistant (Settings → Areas, labels & zones → Labels).
With it on:
* the voice is told to ask first before changing those devices, as with the "ask first" kinds;
* guarded control always asks for them;
* what the house does by itself (routines it took over, warming the heating) asks first for them, as at the "ask"
  trust level, and does nothing if nobody answers.
Off: the label means nothing to Sentient. Nothing is stored.
"""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

CONF_ASK_FIRST_LABEL_ON = "ask_first_by_label"
CONF_ASK_FIRST_LABEL = "ask_first_label"
DEFAULT_ASK_FIRST_LABEL = "Sentient: ask first"


def labelled(hass: HomeAssistant, options: dict[str, Any]) -> set[str]:
    """Entities carrying the ask-first label (empty when the setting is off or the label doesn't exist)."""
    if not options.get(CONF_ASK_FIRST_LABEL_ON):
        return set()
    from homeassistant.helpers import entity_registry as er, label_registry as lr

    name = str(options.get(CONF_ASK_FIRST_LABEL) or DEFAULT_ASK_FIRST_LABEL).strip()
    label = lr.async_get(hass).async_get_label_by_name(name) if name else None
    if label is None:
        return set()
    return {e.entity_id for e in er.async_entries_for_label(er.async_get(hass), label.label_id)}


def asks_first(hass: HomeAssistant, options: dict[str, Any], entity_id: str) -> bool:
    return entity_id in labelled(hass, options)
