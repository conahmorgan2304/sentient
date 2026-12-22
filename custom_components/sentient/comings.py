"""When each person really came home or went out.

Home Assistant sets a person's state again when it starts, so its "last changed" is then the restart: 22 Dec, live, the
voice was told someone had just got home at 14:16 and again at 16:55, both of them restarts. The last real change is kept
here, across restarts. When it isn't known (they moved while Home Assistant was off), nothing is said about when.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

KEY = f"{DOMAIN}_comings"
STARTING = timedelta(minutes=10)  # a first reading this soon after starting says where someone is, not that they moved
NO_READING = (STATE_UNKNOWN, STATE_UNAVAILABLE)


class Comings:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.comings")
        self.people: dict[str, dict[str, str | None]] = {}  # person -> {"state", "since": iso or None when not known}
        self._started = dt_util.utcnow()
        self._unsub = None

    async def async_start(self) -> None:
        self._started = dt_util.utcnow()
        saved = (await self._store.async_load() or {}).get("people")
        self.people = {k: dict(v) for k, v in saved.items() if isinstance(v, dict)} if isinstance(saved, dict) else {}
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed, event_filter=self._person)
        for state in self.hass.states.async_all("person"):
            self._note(state, None)
        self.hass.data[KEY] = self

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self.hass.data.get(KEY) is self:
            self.hass.data.pop(KEY)

    @staticmethod
    @callback
    def _person(data: EventStateChangedData) -> bool:
        return data["entity_id"].startswith("person.")

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        if (new := event.data["new_state"]) is not None:
            self._note(new, event.data["old_state"])

    @callback
    def _note(self, new: State, old: State | None) -> None:
        if new.state in NO_READING or (known := self.people.get(new.entity_id) or {}).get("state") == new.state:
            return  # nothing learned, or back from a gap in the readings to where they already were
        moved = old is not None and old.state not in NO_READING
        settled = bool(known) and dt_util.utcnow() - self._started >= STARTING
        self.people[new.entity_id] = {"state": new.state, "since": new.last_changed.isoformat() if moved or settled else None}
        self._store.async_delay_save(lambda: {"people": self.people}, 5)

    def since(self, state: State) -> datetime | None:
        known = self.people.get(state.entity_id) or {}
        return dt_util.parse_datetime(known.get("since") or "") if known.get("state") == state.state else None


def there_since(hass: HomeAssistant, state: State) -> datetime | None:
    """When this person really got to where they are now, or None when that isn't known."""
    comings = hass.data.get(KEY)
    return comings.since(state) if comings is not None else state.last_changed
