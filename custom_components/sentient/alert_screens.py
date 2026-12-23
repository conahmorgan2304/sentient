"""Puts wall tablets back when a restart leaves them stuck on a door alert. No AI.

A house shows a live camera alert by reserving the tablets (``sentient.reserve_tablet_camera``), opening an alert page on
them, and opening their usual page again a little later. That second half is a waiting script, and a restart ends every
waiting script. The tablets then stay on the alert page, often black, until somebody resets them.

Sentient is told which tablets are reserved and for how long, so it can finish the job:

* **While an alert is up** it notes, for each Kiosk Satellite tablet, the page the alert opened. The note is on disk
  straight away, and is thrown away as soon as the tablet leaves that page or the alert's time is over.
* **When Sentient starts with Home Assistant**, a note still there means that a restart cut the alert short. Once the
  tablet is back, and any time the alert had left is over, a tablet still on that page is sent to its own default
  dashboard.

A tablet on any other page, or with Hold mode on, is left alone. So is a page that the alert didn't open itself. There's
a switch in Settings (Tablet screen, on by default); switching it off deletes the notes.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from typing import Any, Callable

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CONF_CLEAR_ALERTS = "clear_stuck_alerts"
DEFAULT = True
LEARN = timedelta(seconds=10)  # the alert's page opens just after the tablets are reserved; later moves are somebody's
GRACE = 10  # seconds after an alert's time for the house's own script to put the tablet back
GIVE_UP = 15 * 60  # a tablet that hasn't come back by then starts on its own page anyway
CHECK = 20  # seconds for a tablet to open its page before it's asked again
TRIES = 3
CALL_TIMEOUT = 10
_NOTIFICATION = "_notification"
_UNSET = {STATE_UNAVAILABLE, STATE_UNKNOWN, ""}


def _controls(hass: HomeAssistant, service: str) -> dict[str, str]:
    """A tablet's own page, default page and Hold mode entities, from the name of its notification action."""
    node = service.removesuffix(_NOTIFICATION)
    registry = er.async_get(hass)
    found: dict[str, str] = {}
    for entry in hass.config_entries.async_entries("esphome"):
        if str(entry.data.get("device_name") or "").replace("-", "_") != node:
            continue
        for item in er.async_entries_for_config_entry(registry, entry.entry_id):
            # "<mac>/0/select/Dashboard view", or "<mac>-select-dashboard_view" from older versions of ESPHome
            name = item.unique_id.replace("/", "-").rsplit("-", 1)[-1].lower().replace(" ", "_")
            key = {("select", "dashboard_view"): "page", ("select", "default_dashboard"): "default",
                   ("switch", "hold_mode"): "hold"}.get((item.domain, name))
            if key and item.disabled_by is None:
                found[key] = item.entity_id
    return found


class AlertScreens:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.alert_screens")
        self._notes: dict[str, dict[str, Any]] = {}  # notification action -> {"until", "before", "page"}
        self._learning: dict[str, datetime] = {}
        self._cut: dict[str, int] = {}  # tablets a restart left on an alert -> how often they've been asked to leave
        self._watching: Callable[[], None] | None = None
        self._timers: dict[str, Callable[[], None]] = {}
        self._unsubs: list[Callable[[], None]] = []
        self._asking: set[str] = set()
        self._requested: dict[str, str] = {}
        self.cleared: list[dict[str, Any]] = []  # the last few tablets put back, for diagnostics

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_CLEAR_ALERTS, DEFAULT))

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        notes = data.get("tablets")
        for service, note in (notes if isinstance(notes, dict) else {}).items():
            if isinstance(note, dict) and dt_util.parse_datetime(str(note.get("until"))):
                self._notes[service] = {key: note.get(key) for key in ("until", "before", "page")}
        if not self._notes:
            return
        if not self.enabled:
            await self.async_forget()
            return
        if self.hass.state is CoreState.running:
            # only Sentient was reloaded: the house's own script is still waiting to put the tablets back
            for service in list(self._notes):
                self._expire_later(service)
            self._watch()
            return
        self._cut = dict.fromkeys(self._notes, 0)
        self._unsubs.append(async_at_started(self.hass, self._started))

    @callback
    def async_stop(self) -> None:
        for unsub in (*self._unsubs, *self._timers.values()):
            unsub()
        self._unsubs.clear()
        self._timers.clear()
        self._asking.clear()
        self._requested.clear()
        self._cut.clear()
        if self._watching:
            self._watching()
            self._watching = None

    async def async_configure(self, options: dict[str, Any]) -> None:
        self.options = options
        if not self.enabled and self._notes:
            await self.async_forget()

    async def async_forget(self) -> None:
        self.async_stop()
        self._notes.clear()
        self._learning.clear()
        self._cut.clear()
        await self._store.async_remove()

    # ----- while an alert is up ---------------------------------------------------------
    async def async_reserved(self, services: list[str], seconds: int) -> None:
        """These tablets are about to show an alert for this long."""
        if not self.enabled:
            return
        now = dt_util.utcnow()
        for name in services:
            service = name.removeprefix("esphome.")
            page = self._page(service)
            if page is None:
                continue  # not a tablet whose page Sentient can see, or it's offline
            note = self._notes.get(service)
            if note is None or page != note["page"]:
                note = self._notes[service] = {"until": now.isoformat(), "before": page, "page": None}
            until = max(dt_util.parse_datetime(note["until"]) or now, now + timedelta(seconds=seconds))
            note["until"] = until.isoformat()
            self._learning[service] = now + LEARN
            self._requested.pop(service, None)
            self._asking.discard(service)
            self._cut.pop(service, None)  # a new alert has its own script to put the tablet back
            self._expire_later(service)
        self._watch()
        await self._save()

    @callback
    def _moved(self, event: Any) -> None:
        entity_id = event.data["entity_id"]
        for service in list(self._notes):
            controls = _controls(self.hass, service)
            if entity_id not in controls.values():
                continue
            if service in self._cut:
                self._try(service)
            elif entity_id == controls.get("page"):
                self._opened(service)

    @callback
    def _opened(self, service: str) -> None:
        note = self._notes[service]
        page = self._page(service)
        if page is None or page == note["page"]:
            return
        learn = self._learning.pop(service, None)
        if page not in (note["before"], self._state(service, "default")) and learn and dt_util.utcnow() <= learn:
            note["page"] = page
            self._save_soon()
        else:  # the alert is over, or somebody chose a page themselves
            self._drop(service)

    @callback
    def _expire_later(self, service: str) -> None:
        @callback
        def over() -> None:
            if not self.hass.is_stopping:  # the script may have been ended already: the note has to outlive this
                self._drop(service)

        self._later(service, self._left(service) + GRACE, over)

    # ----- after a restart --------------------------------------------------------------
    @callback
    def _started(self, _hass: HomeAssistant) -> None:
        self._unsubs.append(async_call_later(self.hass, GIVE_UP + max(map(self._left, self._cut), default=0), self._give_up))
        self._watch()
        for service in list(self._cut):
            self._try(service)

    @callback
    def _give_up(self, _now: datetime) -> None:
        for service in list(self._cut):
            self._drop(service)

    @callback
    def _try(self, service: str) -> None:
        """Send a tablet back if it's there, still on the alert's page and nobody has it on hold."""
        note = self._notes.get(service)
        if note is None or service not in self._cut or self.hass.state is not CoreState.running:
            return
        page, default, hold = (self._state(service, key) for key in ("page", "default", "hold"))
        if page in _UNSET or default in _UNSET or hold in _UNSET:
            return  # not back yet; its next change comes here again
        if note["page"] is None or page != note["page"] or hold == STATE_ON:
            if page == self._requested.get(service) and page != note["page"]:
                self._put_back(service, page)
            self._drop(service)
            return
        if service in self._asking:
            return
        if (left := self._left(service)) > 0:
            self._later(service, left, lambda: self._try(service))
            return
        home = default if default not in (None, page) else note["before"]
        if home in (None, page) or self._cut[service] >= TRIES:
            _LOGGER.warning("Sentient couldn't take %s off the alert a restart left on it", self._name(service))
            self._drop(service)
            return
        self._asking.add(service)
        self.hass.async_create_task(self._async_ask(service), eager_start=False)

    async def _async_ask(self, service: str) -> None:
        # This task starts on a later turn. A new alert, Hold, a manual page
        # change or an unload may have cancelled the recovery in the meantime.
        note = self._notes.get(service)
        if (not self.enabled or service not in self._cut or note is None or self.hass.state is not CoreState.running):
            self._asking.discard(service)
            return
        page, default, hold = (self._state(service, key) for key in ("page", "default", "hold"))
        home = default if default not in (None, page) else note["before"]
        if (page != note["page"] or page in _UNSET or default in _UNSET or hold in _UNSET or hold == STATE_ON
                or self._left(service) or home in (None, page)):
            self._asking.discard(service)
            self._try(service)
            return
        self._cut[service] += 1
        self._requested[service] = home
        try:
            async with asyncio.timeout(CALL_TIMEOUT):
                await self.hass.services.async_call(
                    "select", "select_option",
                    {"entity_id": _controls(self.hass, service).get("page"), "option": home}, blocking=True,
                )
        except Exception as err:  # noqa: BLE001 - one tablet that's asleep must not stop the others
            _LOGGER.debug("Sentient couldn't open %s on %s: %s", home, service, err)
        if service not in self._cut:
            self._asking.discard(service)
            return

        @callback
        def check() -> None:
            self._asking.discard(service)
            self._try(service)

        if self._page(service) == home:
            check()
        else:
            self._later(service, CHECK, check)

    @callback
    def _put_back(self, service: str, page: str) -> None:
        name = self._name(service)
        self.cleared = [{"time": dt_util.utcnow().isoformat(), "tablet": service, "page": page}, *self.cleared][:5]
        _LOGGER.info("A restart left %s on an alert; Sentient opened %s again", name, page)
        rt = self._rt()
        if rt is not None and getattr(rt, "timeline", None) is not None:
            rt.timeline.add("health", f"{name} is back on its usual page after a restart", recovered=True)

    # ----- shared -----------------------------------------------------------------------
    def _state(self, service: str, key: str) -> str | None:
        """None for a tablet without that entity; an unset state for one that isn't back yet."""
        entity_id = _controls(self.hass, service).get(key)
        if entity_id is None:
            return STATE_UNAVAILABLE if key == "page" else None
        state = self.hass.states.get(entity_id)
        return state.state if state else STATE_UNAVAILABLE

    def _page(self, service: str) -> str | None:
        page = self._state(service, "page")
        return None if page in _UNSET else page

    def _name(self, service: str) -> str:
        entity_id = _controls(self.hass, service).get("page")
        entry = er.async_get(self.hass).async_get(entity_id) if entity_id else None
        if entry and entry.device_id:
            from homeassistant.helpers import device_registry as dr

            device = dr.async_get(self.hass).async_get(entry.device_id)
            if device and (device.name_by_user or device.name):
                return device.name_by_user or device.name
        return service.removesuffix(_NOTIFICATION).replace("_", " ")

    def _left(self, service: str) -> float:
        until = dt_util.parse_datetime(self._notes[service]["until"])
        return max(0.0, (until - dt_util.utcnow()).total_seconds())

    @callback
    def _later(self, service: str, seconds: float, action: Callable[[], None]) -> None:
        if unsub := self._timers.pop(service, None):
            unsub()

        @callback
        def run(_now: datetime) -> None:
            self._timers.pop(service, None)
            action()

        self._timers[service] = async_call_later(self.hass, seconds, run)

    @callback
    def _watch(self) -> None:
        if self._watching:
            self._watching()
            self._watching = None
        ids = {entity_id for service in self._notes for entity_id in _controls(self.hass, service).values()}
        if ids:
            self._watching = async_track_state_change_event(self.hass, sorted(ids), self._moved)

    @callback
    def _drop(self, service: str) -> None:
        if self._notes.pop(service, None) is None:
            return
        self._learning.pop(service, None)
        self._requested.pop(service, None)
        self._asking.discard(service)
        self._cut.pop(service, None)
        if unsub := self._timers.pop(service, None):
            unsub()
        self._watch()
        self._save_soon()

    @callback
    def _save_soon(self) -> None:
        self.hass.async_create_task(self._save())

    async def _save(self) -> None:
        """Straight away: the restart this is for may be seconds off. Home Assistant holds it for its own last write
        when it's already stopping."""
        await self._store.async_save({"tablets": {service: dict(note) for service, note in self._notes.items()}})
