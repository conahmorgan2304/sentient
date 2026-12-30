"""Camera pop-ups on wall tablets. No AI.

The camera summaries (Frigate's, or Sentient's own clip watch) only reached the timeline, the AI VISION page and the
voice. Nothing appeared on the tablets when someone was at the gate or the door.

With this on, the tablets show a card over whatever they're showing:

* **The doorbell rings** — straight away: "Someone's at the door." with a fresh picture from the door camera.
* **A summary arrives** for one of the clip-watch cameras — the camera's name and time, the summary, and the picture
  of what Frigate saw. A summary Frigate rated as a possible threat is shown as a warning.

Tablets running the Kiosk Satellite app are found by themselves, from the notification action each one adds to
Home Assistant (``esphome.<tablet>_notification``). The card is silent: the doorbell and the speakers already make the
sound. It stays up for a minute, or until it's tapped. The same summary also goes up on Sentient's own screen card when
that's switched on.

There's a switch in Settings (Tablet screen, off by default). Nothing is stored.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from time import monotonic
from typing import Any, Callable

from homeassistant.core import HomeAssistant, SupportsResponse, callback
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

CONF_POPUPS = "tablet_popups"
DEFAULT = False
CONF_POPUP_SECONDS = "tablet_popup_seconds"
DEFAULT_POPUP_SECONDS = 15
MIN_POPUP_SECONDS = 5
MAX_POPUP_SECONDS = 120
FRESH = timedelta(minutes=10)  # a summary of something older than this isn't news any more
RING_GAP = timedelta(seconds=30)  # one ring card per press, not one per bounce of the button
CALL_TIMEOUT = 10
CLEAR_TIMEOUT = 1
MAX_CARDS = 4  # the kiosk only keeps its four latest cards
# The fields of Kiosk Satellite's notification action: every one is required by ESPHome.
FIELDS = frozenset({"message", "title", "duration", "type", "chime", "scale", "icon", "chime_file", "volume", "image"})
_NOT_A_BELL = {"occupancy", "motion", "presence", "moving"}

AT_THE_DOOR = "Someone's at the door."


def tablets(hass: HomeAssistant) -> list[str]:
    """The notification action of every Kiosk Satellite tablet, e.g. "ks_hallway_notification"."""
    found = []
    for name, service in hass.services.async_services_for_domain("esphome").items():
        if not name.endswith("_notification"):
            continue
        schema = getattr(getattr(service, "schema", None), "schema", None)
        if isinstance(schema, dict) and FIELDS <= {str(key) for key in schema}:
            found.append(name)
    return sorted(found)


def is_bell(hass: HomeAssistant, entity_id: str, doorstep: list[str] | tuple[str, ...] = ()) -> bool:
    """A doorbell press, not someone walking past: an event entity, or a button-like binary sensor."""
    if entity_id in doorstep:
        return False
    state = hass.states.get(entity_id)
    if state is None:
        return False
    if state.domain == "event":
        return True
    return state.domain == "binary_sensor" and state.attributes.get("device_class") not in _NOT_A_BELL


class Popups:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._rang: dict[str, datetime] = {}
        self._reserved: dict[str, float] = {}
        self._cards: dict[str, dict[int, float]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self.sent: list[dict[str, Any]] = []  # the last few cards, for diagnostics

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_POPUPS, DEFAULT))

    def _duration(self) -> int:
        try:
            seconds = int(self.options.get(CONF_POPUP_SECONDS, DEFAULT_POPUP_SECONDS))
        except (TypeError, ValueError, OverflowError):
            return DEFAULT_POPUP_SECONDS
        return max(MIN_POPUP_SECONDS, min(MAX_POPUP_SECONDS, seconds))

    @callback
    def ring(self, trigger: str, camera: str | None) -> bool:
        """The doorbell rang: a card with a fresh picture from the door camera. True if one went up."""
        if not self.enabled:
            return False
        now = dt_util.utcnow()
        if (last := self._rang.get(trigger)) and now - last < RING_GAP:
            return False
        self._rang[trigger] = now
        image = f"/api/camera_proxy/{camera}" if camera and self.hass.states.get(camera) is not None else ""
        where = self._name(camera) if camera else ""
        return self._send(title=where, message=AT_THE_DOOR, kind="info", icon="mdi:doorbell", image=image,
                          translate_message=True)

    @callback
    def clip(self, item: dict[str, Any]) -> bool:
        """A camera summary was recorded (clipwatch): a card with what was seen. True if one went up."""
        if not self.enabled:
            return False
        try:
            when = dt_util.parse_datetime(item["time"])
        except (KeyError, TypeError, ValueError):
            return False
        if when is None or dt_util.utcnow() - when > FRESH:
            return False  # a check now on an old review, or a late summary: not news
        camera = f"camera.{item['camera']}"
        threat = item.get("threat")
        kind = item.get("kind")  # someone from the house, or a delivery, isn't a warning whatever Frigate first thought
        warning = kind == "suspicious" or (isinstance(threat, int) and threat >= 1 and kind not in ("household", "delivery"))
        from .clipwatch import exact_event_id

        event = exact_event_id(item)
        # A grouped review or unavailable event still deserves its text card;
        # neither an arbitrary constituent thumbnail nor a live image can
        # document its entire earlier description.
        image = f"/api/frigate/notifications/{event}/thumbnail.jpg" if event else ""
        title = f"{self._name(camera)} · {dt_util.as_local(when).strftime('%H:%M')}"
        sent = self._send(title=title, message=str(item.get("summary") or ""), kind="warning" if warning else "info",
                          icon="mdi:cctv", image=image)
        rt = self._rt()
        screen = getattr(rt, "screen", None) if rt is not None else None
        if screen is not None and screen.enabled:
            screen.show(f"{title} — {item.get('summary') or ''}", f"clip:{item['camera']}", alert=warning,
                        camera=camera if event and self.hass.states.get(camera) is not None else None)
        return sent

    async def async_reserve(self, services: list[str], seconds: int) -> None:
        """Give these kiosks' live view priority without clearing other notifications."""
        if not self.enabled:
            return
        found = set(tablets(self.hass))
        names = {name.removeprefix("esphome.") for name in services} & found
        until = monotonic() + seconds
        for name in names:
            self._reserved[name] = max(self._reserved.get(name, 0), until)
        await asyncio.gather(*(self._async_clear(name) for name in names))

    def _busy(self, service: str) -> bool:
        return self._reserved.get(service, 0) > monotonic()

    def _recent_cards(self, service: str) -> dict[int, float]:
        now = monotonic()
        cards = {card_id: until for card_id, until in self._cards.get(service, {}).items() if until > now}
        self._cards[service] = cards
        return cards

    async def _async_clear(self, service: str) -> None:
        try:
            async with asyncio.timeout(CLEAR_TIMEOUT), self._locks.setdefault(service, asyncio.Lock()):
                await self._async_dismiss(service)
        except TimeoutError:
            _LOGGER.debug("Timed out clearing Sentient camera cards on %s", service)

    async def _async_dismiss(self, service: str) -> None:
        dismiss = f"{service}_dismiss"
        if not self.hass.services.has_service("esphome", dismiss):
            return
        cards = self._recent_cards(service)
        for card_id in tuple(cards):
            try:
                await self.hass.services.async_call("esphome", dismiss, {"id": card_id}, blocking=True)
            except Exception as err:  # noqa: BLE001 - an offline kiosk must not delay the live view
                _LOGGER.debug("Sentient couldn't dismiss a camera card on %s: %s", service, err)
            else:
                cards.pop(card_id, None)

    async def _async_send_card(self, service: str, data: dict[str, Any]) -> None:
        async with self._locks.setdefault(service, asyncio.Lock()):
            if not self.enabled or self._busy(service):
                return
            try:
                async with asyncio.timeout(CALL_TIMEOUT):
                    supports_id = self.hass.services.supports_response("esphome", service)
                    if supports_id is not SupportsResponse.NONE:
                        response = await self.hass.services.async_call(
                            "esphome", service, data, blocking=True, return_response=True,
                        )
                    else:
                        await self.hass.services.async_call("esphome", service, data, blocking=True)
                        response = None
                card_id = response.get("id") if isinstance(response, dict) else None
                if type(card_id) is int and card_id > 0:
                    cards = self._recent_cards(service)
                    cards[card_id] = monotonic() + data["duration"]
                    while len(cards) > MAX_CARDS:
                        cards.pop(next(iter(cards)))
                    if self._busy(service):  # navigation claimed the tablet while this call was in flight
                        async with asyncio.timeout(CLEAR_TIMEOUT):
                            await self._async_dismiss(service)
            except Exception as err:  # noqa: BLE001 - one offline kiosk must not stop the others
                _LOGGER.debug("Sentient couldn't show a pop-up with %s: %s", service, err)

    def _name(self, camera: str) -> str:
        state = self.hass.states.get(camera)
        if state is not None and isinstance(state.name, str) and state.name:
            return state.name
        return camera.split(".", 1)[-1].replace("_", " ").strip().capitalize()

    def _send(self, *, title: str, message: str, kind: str, icon: str, image: str,
              translate_message: bool = False) -> bool:
        found = [service for service in tablets(self.hass) if not self._busy(service)]
        if not found or not message:
            return False

        async def send() -> None:
            from .phrases import async_written

            text = await async_written(self.hass, self.options, message) if translate_message else message
            data = {"title": title, "message": text, "duration": self._duration(), "type": kind, "chime": False,
                    "scale": 1.4, "icon": icon, "chime_file": "", "volume": 0, "image": image}
            await asyncio.gather(*(self._async_send_card(service, data) for service in found))

        self.sent = [{"time": dt_util.utcnow().isoformat(), "title": title, "kind": kind, "tablets": found},
                     *self.sent][:5]
        self.hass.async_create_task(send(), eager_start=False)
        return True
