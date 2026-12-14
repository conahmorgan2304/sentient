"""What people can call an entity, as plain text only.

Home Assistant can store a computed-name placeholder in an entity's aliases. Code that
joins, cleans or compares alias text must never see it, so every lookup goes through here.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


def text_aliases(hass: HomeAssistant, entry: Any) -> list[str]:
    """The entity's aliases as non-empty strings, resolving a computed name when HA can."""
    if entry is None:
        return []
    resolve = getattr(er, "async_get_entity_aliases", None)
    try:
        raw = resolve(hass, entry) if resolve else entry.aliases
    except Exception:  # noqa: BLE001 - an odd registry entry must never stop an answer
        raw = getattr(entry, "aliases", ()) or ()
    return [alias for alias in (raw or ()) if isinstance(alias, str) and alias.strip()]
