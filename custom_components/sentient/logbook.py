"""Names what Sentient switched by itself in Home Assistant's own Activity (own.py says when and why)."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.logbook import LOGBOOK_ENTRY_ENTITY_ID, LOGBOOK_ENTRY_MESSAGE, LOGBOOK_ENTRY_NAME
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN
from .own import EVENT_ACTION


@callback
def async_describe_events(hass: HomeAssistant, async_describe_event: Callable) -> None:
    @callback
    def describe(event: Event) -> dict[str, str]:
        data = event.data
        changed = f"changed {data.get('name') or data.get('entity_id')}"
        return {LOGBOOK_ENTRY_NAME: "Sentient",
                LOGBOOK_ENTRY_MESSAGE: f"{changed}: {data['reason']}" if data.get("reason") else changed,
                LOGBOOK_ENTRY_ENTITY_ID: data.get("entity_id")}

    async_describe_event(DOMAIN, EVENT_ACTION, describe)
