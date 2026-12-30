"""Announcements: said straight away when something happens — the doorbell, the gate opening.

Set up on the Settings page: what to watch, what to say (a few ways, picked at random), on which
speakers, whether it gets through quiet hours, other things that mean the same visit (the doorbell pressed, or
someone reaching the doorstep: whichever comes first is said, the other is a repeat), and a door that means "someone's just going out"
(the gate opening within a minute or so of the back door OPENING isn't news: someone's going out to the
garden. Only when the door opened counts, never whether it happens to be standing open). Afterwards the house keeps
other chatter back for a minute so nothing talks over it.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .announcement_routing import eligible, exclusions, speaker_area
from .const import CONF_SPEECH_DELIVERY_HISTORY
from .items import Items
from .kinds import variant
from .numeric import finite_float
from .request_evidence import privacy_stamp
from .shortcuts import async_run_actions

_LOGGER = logging.getLogger(__name__)
_EVENTISH = ("event", "input_button", "button", "scene")
HOLD_AFTER = 60  # seconds of quiet after an announcement
OPEN_STATES = ("on", "open", "opening", "unlocked")
# someone leaving can be seen up to five seconds before the door sensor opens. Later than this, whoever was on the
# doorstep walked up to it (24 Dec: people who went in 7 s after reaching the step were logged as going out)
DOOR_LAG = timedelta(seconds=6)
SIGHTING_GRACE = 10  # seconds a doorstep sighting waits to see whether the skip door opens (someone going out)


def fired(new, old, to_state: str | None) -> bool:
    if new is None or old is None or old.state in ("unavailable", "unknown") or new.state in ("unavailable", "unknown"):
        return False
    if new.domain in _EVENTISH:
        return new.state != old.state
    want = (to_state or "on").strip()
    return new.state == want and old.state != want


class Announcements:
    def __init__(self, hass: HomeAssistant, items: Items, runtime: Callable[[], Any]) -> None:
        self.hass = hass
        self.items = items
        self._rt = runtime
        self._unsub = None
        self._event_unsubs: dict[str, Any] = {}
        # When each door was last SEEN opening. A state's last_changed can't stand in for it: a restart, or a sensor
        # dropping out, starts it again, so a door open for ages looked just opened and hid the gate (23 Dec). If nobody
        # saw it open, the announcement is said.
        self._opened: dict[str, datetime] = {}
        self._skip_sources: dict[str, float] = {}
        self._skipped: dict[str, Any] = {}  # when a sighting was last left unsaid, so the timeline notes it once
        self._waiting: dict[str, Any] = {}  # sightings waiting to see whether the skip door opens: item id -> when seen
        self._unsub_wait: dict[str, Any] = {}

    @callback
    def async_start(self) -> None:
        widened = False
        for item in self.items.items.values():
            if item.get("skip_entity") and item.get("skip_seconds") == 30 and not item.get("skip_widened"):
                item["skip_seconds"] = 90  # the old default was too short to walk from the back door to the gate
                item["skip_widened"] = widened = True
        if widened:
            self.items._save()
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed)
        self.items.listeners.append(self._resubscribe)
        self._resubscribe()

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        for unsub in self._event_unsubs.values():
            unsub()
        self._event_unsubs.clear()
        for unsub in self._unsub_wait.values():
            unsub()
        self._unsub_wait.clear()
        self._waiting.clear()
        self._opened.clear()
        self._skip_sources.clear()
        if self._resubscribe in self.items.listeners:
            self.items.listeners.remove(self._resubscribe)

    @callback
    def _resubscribe(self) -> None:
        """Listen for configured events and retain only configured skip-source openings."""
        enabled = self.items.enabled()
        skips: dict[str, float] = {}
        for item in enabled:
            entity = item.get("skip_entity")
            if isinstance(entity, str) and entity:
                seconds = min(600.0, max(0.0, finite_float(item.get("skip_seconds")) or 0.0))
                # A sighting may precede its skip contact and wait for grace.
                skips[entity] = max(skips.get(entity, 0.0), seconds, SIGHTING_GRACE + DOOR_LAG.total_seconds())
        now = dt_util.utcnow()
        self._opened = {source: opened for source, opened in self._opened.items()
                        if source in skips and self._skip_sources.get(source) == skips[source]
                        and timedelta(0) <= now - opened <= timedelta(seconds=skips[source])}
        self._skip_sources = skips
        wanted = {str(i["event_type"]).strip() for i in enabled if str(i.get("event_type") or "").strip()}
        for et in list(self._event_unsubs):
            if et not in wanted:
                self._event_unsubs.pop(et)()
        for et in wanted - set(self._event_unsubs):
            @callback
            def _on_event(event: Event, et: str = et) -> None:
                for item in self.items.enabled():
                    if str(item.get("event_type") or "").strip() == et:
                        self._fire(item)

            self._event_unsubs[et] = self.hass.bus.async_listen(et, _on_event)

    @callback
    def _changed(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if entity_id in self._skip_sources:
            def observed(state):
                return (state is not None and state.state not in ("unavailable", "unknown")
                        and not state.attributes.get("restored") and not state.attributes.get("assumed_state"))

            if not observed(new) or not observed(old):
                # A disconnect, restored or assumed state breaks continuity.
                # Never suppress a real announcement on earlier evidence from it.
                self._opened.pop(entity_id, None)
            elif new.state in OPEN_STATES and old.state not in OPEN_STATES:
                self._opened[entity_id] = dt_util.utcnow()
        for item in self.items.enabled():
            if not item.get("event_type") and item.get("entity") == entity_id and fired(new, old, item.get("to_state")):
                self._fire(item)
            elif entity_id in (item.get("also_entities") or []) and fired(new, old, "on"):
                self._fire(item, sighting=True)  # another way the same thing shows up; the first one wins

    @callback
    def _fire(self, item: dict[str, Any], *, sighting: bool = False) -> None:
        """Say it, unless it's a repeat or (see skip) someone going out.

        With 'also' triggers (someone seen on the doorstep), the skip applies only to those sightings: a press of
        the doorbell is someone asking to be let in, so it's always said. Live 17 Nov: the front door opened at
        10:27:18, someone was seen on the doorstep at 10:27:23 — them going out — and it said "Someone is at the front door".

        Someone leaving can also be seen BEFORE the door sensor opens (30 Nov 15:25 and 15:44: the camera saw them
        up to five seconds ahead). So a sighting with a skip door waits a few seconds and looks again.
        """
        now = dt_util.utcnow()
        if sighting and item.get("skip_entity") and item.get("also_entities"):
            if item["id"] in self._waiting:
                return  # already waiting to see whether the door opens
            self._waiting[item["id"]] = now
            self._unsub_wait[item["id"]] = async_call_later(self.hass, SIGHTING_GRACE, partial(self._after_grace, item["id"]))
            return
        self._decide(item, sighting=sighting, seen=now)

    @callback
    def _after_grace(self, item_id: str, _now: datetime | None = None) -> None:
        seen = self._waiting.pop(item_id, None)
        self._unsub_wait.pop(item_id, None)
        item = self.items.items.get(item_id)
        if seen is None or item is None or not item.get("enabled", True):
            return
        last = dt_util.parse_datetime(item.get("last") or "")
        if last and last >= seen:
            return  # a doorbell press got there first: that was this visit
        self._decide(item, sighting=True, seen=seen)

    @callback
    def _decide(self, item: dict[str, Any], *, sighting: bool, seen: datetime) -> None:
        rt = self._rt()
        now = dt_util.utcnow()
        last = dt_util.parse_datetime(item.get("last") or "")
        if last and now - last < timedelta(seconds=float(item.get("cooldown_seconds") or 0)):
            return
        if (skip := item.get("skip_entity")) and (sighting or not item.get("also_entities")):
            st = self.hass.states.get(skip)
            opened = self._opened.get(skip)  # seen opening; see __init__
            why = None
            if (opened is not None and (st is None or st.state in ("unavailable", "unknown")
                    or st.attributes.get("restored") or st.attributes.get("assumed_state")
                    or not timedelta(0) <= now - opened <= timedelta(seconds=self._skip_sources.get(skip, 0.0)))):
                self._opened.pop(skip, None)
                opened = None
            if st is not None and opened is not None and (
                opened - seen <= DOOR_LAG if opened >= seen
                else now - opened <= timedelta(seconds=min(600.0, max(0.0, finite_float(item.get("skip_seconds")) or 0.0)))
            ):
                why = f"{st.name} had just opened — someone coming or going"
            if why:
                # not counted as said: a doorbell press straight after must still get through
                noted = self._skipped.get(item["id"])
                if not noted or now - noted >= timedelta(seconds=float(item.get("cooldown_seconds") or 0)):
                    rt.timeline.passing(f"{item['name']}: not announced", why)
                    self._skipped[item["id"]] = now
                if not item.get("also_entities"):
                    self.items.update(item["id"], last=now.isoformat())
                return
        if (muted := self._muted(item, rt)):
            # shushed on purpose: say nothing, but still do the "also do" actions (e.g. show the camera)
            noted = self._skipped.get(item["id"])
            if not noted or now - noted >= timedelta(seconds=float(item.get("cooldown_seconds") or 0)):
                rt.timeline.add("noticed", f"{item['name']}: not announced", f"shushed ({muted})")
                self._skipped[item["id"]] = now
            self.items.update(item["id"], last=now.isoformat())
            if item.get("actions"):
                self.hass.async_create_task(self._actions(item))
            return
        self.items.update(item["id"], last=now.isoformat())
        self.hass.async_create_task(self.async_announce(item))

    def _muted(self, item: dict[str, Any], rt: Any) -> str | None:
        """What the household shushed that covers this announcement, if anything (any announcement, not just the gate)."""
        mutes = getattr(rt, "mutes", None)
        return mutes.announcement_muted(item) if mutes is not None else None

    def _speaker_allowed(self, item: dict, speaker: str) -> bool:
        excluded = exclusions(item)
        if not excluded or not eligible(self.hass, item, self._rt().options):
            return True
        area_id = speaker_area(self.hass, speaker)
        return area_id is not None and area_id not in excluded

    def deferred_allows(self, source: str | None, item_id: str | None, speaker: str) -> bool:
        """A deferred announcement does not get a second, unrestricted route."""
        if not (source and source.startswith("announce:")):
            return True
        if item_id is not None:
            item = self.items.items.get(item_id)
            return item is None or self._speaker_allowed(item, speaker)
        # Older entries only have a name. Preserve delivery unless it reliably
        # identifies an announcement that is eligible for the room policy.
        same_name = [item for item in self.items.items.values() if source == f"announce:{item['name']}"]
        return len(same_name) != 1 or self._speaker_allowed(same_name[0], speaker)

    async def async_announce(self, item: dict[str, Any]) -> dict[str, Any]:
        rt = self._rt()
        message = variant(item.get("messages")) or item["name"]
        speakers = [s for s in item.get("speakers") or [] if self.hass.states.get(s)] or None
        priority = "urgent" if item.get("through_quiet") else "normal"
        tasks = []
        if item.get("actions"):
            tasks.append(self.hass.async_create_task(self._actions(item)))
        routing = {}
        if item.get("room_exclusions_enabled") is True and eligible(self.hass, item, rt.options):
            history_stamp = privacy_stamp(rt)
            item_id = item["id"]
            seen: list[str | None] = []
            blocked: set[str] = set()

            def allowed(speaker: str) -> bool:
                current = self.items.items.get(item_id)
                if current is not None and not self._speaker_allowed(current, speaker):
                    blocked.add(speaker)
                    return False
                return True

            def observe_route(candidates: list[str]) -> None:
                if not rt.speech.guest_mode and rt.options.get(CONF_SPEECH_DELIVERY_HISTORY, True):
                    seen.extend(dict.fromkeys(speaker_area(self.hass, target) for target in candidates))

            routing = {"speaker_allowed": allowed, "observe_route": observe_route}
        result = await rt.speech.async_say(
            message, priority, speakers, source=f"announce:{item['name']}", translate_urgent=True,
            announcement_id=item["id"], **routing,
        )
        if (routing and seen and not rt.speech.guest_mode
                and rt.options.get(CONF_SPEECH_DELIVERY_HISTORY, True) and history_stamp == privacy_stamp(rt)):
            detail = "Room exclusion applied" if blocked else "Speaker selection recorded"
            rt.timeline.add("noticed", item["name"], detail,
                            announcement_route={"id": item_id, "areas": seen})
        rt.speech.hold(HOLD_AFTER)  # nothing else chatters over it for a minute
        for t in tasks:
            await t
        return result.as_dict()

    async def _actions(self, item: dict[str, Any]) -> None:
        await asyncio.sleep(1.5)  # let the speaker start talking first; switching screens can hold it up
        try:
            await async_run_actions(self.hass, item["actions"], item["name"])
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Announcement %s: actions failed: %s", item["name"], err)
