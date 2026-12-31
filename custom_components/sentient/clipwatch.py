"""Clip watching: what happened on the cameras, written down as it happens.

With this on, when Frigate finishes a review on one of the chosen cameras (an alert, a detection in a zone,
or any detection — a setting), Sentient fetches that stretch of recording, has the AI watch it once, and
keeps a sentence: "Gate 14:10 — a man walked a dog past". Those sentences go on the timeline and the
Sentient page, the voice answers "what happened at the gate this afternoon?" from them without another AI
call, and — if chosen — the phones get the ones worth a look. Never spoken.

Or, if Frigate's own AI review summaries are switched on in Frigate, Sentient can use those instead and make
no AI call of its own. Its notes say what happened but not who it was, so they're sorted here: by the words and
what Frigate detected first and, if "second look" is on, by one AI look at the clip when those don't settle it.
A look can name someone from the house or spot a delivery; it never clears a stranger Frigate warned about, and
Frigate's highest warning is written down at once, without a look. If a summary never arrives (its AI was busy or over
a limit), "cover" has Sentient watch that alert's clip itself a little later.

Optional "whose" says which household member it was. A face counts only when Frigate's own recognition, on this
computer, put that name to it: the AI picking a name from a photo isn't enough (24 Dec: with one photo to choose from
it named the same person for two strangers, one with a hood up). The looks people wrote down can name someone too,
but a look never clears a warning.

Privacy: the clip file is deleted once it's watched; summaries are words only (no stranger is ever named) and
are dropped after a few days. Cheap: Frigate's own event messages over MQTT (no polling), a per-camera
cooldown, short clips skipped, long ones cut to 30 seconds, and its own daily allowance on the AI meter.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
import re
import uuid
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .language import write_in_line
from .ai import async_generate
from .media import UnsupportedCodec, read_media
from .const import (
    CLIP_NOTIFY_MODES,
    CLIP_SCOPES,
    CLIP_SOURCES,
    CLIP_WHENS,
    CONF_AI_TASK_ENTITY,
    CONF_CLIP_CAMERAS,
    CONF_CLIP_COVER,
    CONF_CLIP_DAYS,
    CONF_CLIP_KEEP,
    CONF_CLIP_LOOKS,
    CONF_CLIP_NOTIFY,
    CONF_CLIP_SCOPE,
    CONF_CLIP_SECOND_LOOK,
    CONF_CLIP_SOURCE,
    CONF_CLIP_WATCH,
    CONF_CLIP_WHEN,
    CONF_CLIP_WHOSE,
    CONF_FACE_PEOPLE,
    CONF_PERSONA,
    DEFAULT_PERSONA,
    DOMAIN,
)
from .faces import frigate_url
from .notifier import app_platform, phone_apps
from .numeric import finite_float
from .sightlines import sightlines

_LOGGER = logging.getLogger(__name__)

COOLDOWN = timedelta(minutes=5)  # per camera
OCCUPANCY_START_SLOP = 30  # Frigate can track before HA's occupancy state turns on
MIN_SECONDS = 3
MAX_SECONDS = 30
MAX_BYTES = 25 * 1024 * 1024
HEVC = (b"hev1", b"hvc1")
KINDS = ["delivery", "visitor", "household", "passer-by", "animal", "vehicle", "suspicious", "nothing"]
SECOND_LOOK_GAP = timedelta(minutes=2)  # per camera
SECOND_LOOK_WITHIN = 45  # seconds: the note is written down without it after that
COVER_AFTER = 150  # seconds after an alert ends: Frigate's summary, its retries included, has normally come by then
COVER_LOOKUP_TIMEOUT = 3  # local metadata only, never delay the voice pipeline
POST_ALERT_REVIEW_AGE = timedelta(minutes=10)
POST_ALERT_REVIEW_KEEP = 64
# What Frigate's own words settle. English only: a note in another language is left for the second look.
DELIVERY = re.compile(
    r"\b(deliver(y|ies|ing|s|ed)?(?! (van|truck|lorry|vehicle|bike))|couriers?|post(man|woman|person)|postal worker|mail carrier)\b"
    r"|\b(leaves?|left|leaving|drop(s|ped|ping)?( off)?|places?|placed|placing) (a|an|the|some|two|several) (\w+ ){0,2}(parcel|package)s?\b", re.I)
PASSING = re.compile(r"\b(walk|run|jog|cycl|rid|driv|pass|stroll|hurr)\w*\s+(past|by)\b|\bpassers?-?by\b", re.I)
ANIMALS = {"cat", "dog", "bird", "fox", "horse", "cow", "sheep", "bear", "deer", "rabbit", "raccoon", "squirrel", "hedgehog"}
VEHICLES = {"car", "motorcycle", "bus", "truck", "van", "bicycle", "boat"}
POST_ALERT_UNCERTAIN = re.compile(
    r"\b(?:suspicious|unclear|uncertain|possibly|maybe|loiter\w*|linger\w*|attempt\w*|"
    r"forc\w*|break\w*|damage\w*|trying|looking into|tamper\w*|intrud\w*|"
    r"identif\w*|recognis\w*|recogniz\w*|named|known as)\b", re.I)
SCOPES, WHENS, NOTIFY, SOURCES = CLIP_SCOPES, CLIP_WHENS, CLIP_NOTIFY_MODES, CLIP_SOURCES


def sort_note(summary: str, threat: float | None, objects: list[Any]) -> str | None:
    """What a Frigate note is about, from its words and what Frigate detected, or None if they don't settle it.

    A warning (threat 1 or 2) is always "suspicious" here: words alone never clear one."""
    if threat is not None and threat >= 1:
        return "suspicious"
    seen = {str(o).removesuffix("-verified") for o in objects}
    if seen and "person" not in seen:
        if seen <= ANIMALS:
            return "animal"
        if seen <= VEHICLES:
            return "vehicle"
    if DELIVERY.search(summary):
        return "delivery"
    return "passer-by" if PASSING.search(summary) else None


def frigate_prefix(hass: HomeAssistant) -> str:
    for entry in hass.config_entries.async_entries("frigate"):
        for src in (entry.options, entry.data):
            if prefix := src.get("topic_prefix") or src.get("mqtt_topic_prefix"):
                return str(prefix).strip("/")
    return "frigate"


def clip_link(event: str, camera: str, platform: str | None) -> str:
    """Where a notification's Play clip button goes. An iPhone can't play Frigate's mp4 through Home Assistant's
    notification proxy (it needs byte-range replies), but it plays the same clip as a stream; everything else,
    including a phone that can't be told apart, keeps the mp4."""
    from urllib.parse import quote

    if platform == "ios":
        return f"/api/frigate/notifications/{quote(event, safe='')}/{quote(camera, safe='')}/master.m3u8"
    return f"/api/frigate/notifications/{quote(event, safe='')}/clip.mp4"


def _summary(review: dict[str, Any]) -> str:
    """The words of Frigate's own summary of a review, or "" if it has none."""
    meta = (review.get("data") or {}).get("metadata")
    words = (meta.get("shortSummary") or meta.get("title") or meta.get("scene")) if isinstance(meta, dict) else None
    return words.strip() if isinstance(words, str) else ""


def exact_event_id(item):
    """An explicit single-event binding, not a review's arbitrary first detection."""
    from .security_events import safe_id

    event = item.get("event")
    return event if item.get("event_bound") is True and safe_id(event) else None


def _plain(name: str) -> str:
    return name.strip().replace("_", " ").casefold()


def pretty(camera: str) -> str:
    return camera.replace("_", " ").strip().capitalize()



@dataclass(frozen=True, slots=True)
class _PostAlertReview:
    """Fresh accepted review provenance, never persisted or treated as video evidence."""
    signature: tuple
    stamp: tuple
    event_stamp: tuple
    share_stamp: tuple
    accepted: datetime
    item: dict[str, Any]


class ClipWatch:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.clipwatch")
        self.items: list[dict[str, Any]] = []  # newest first
        self._last: dict[str, datetime] = {}
        self._unsubs: list = []
        self.via: str | None = None
        self.skipped: dict[str, int] = {}
        self.recovered_summaries = {"event": 0, "review": 0}
        self._stopped = False
        self._generation = 0
        self._busy: set[str] = set()
        self._sorting: set[tuple[str, str]] = set()  # Frigate notes having their second look: (camera, review)
        self._looked: dict[str, datetime] = {}  # the last second look per camera
        self._waiting: dict[str, Callable[[], None]] = {}  # alerts whose Frigate summary hasn't come: review -> cancel
        self._covered: dict[str, datetime] = {}  # the last look in place of a missing summary, per camera
        self.hevc: set[str] = set()  # cameras that record H.265
        # Existing summaries are retained by ClipWatch; only the additional
        # exact post-alert provenance is short-lived, memory-only.
        self._post_alert_reviews: dict[str, _PostAlertReview] = {}

    # ----- settings -----------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_CLIP_WATCH, False))

    def cameras(self) -> list[str]:
        """Frigate's names for the chosen cameras."""
        return [c.split(".", 1)[-1] for c in self.options.get(CONF_CLIP_CAMERAS) or [] if c]

    def _opt(self, key: str, choices: list[str]) -> str:
        value = self.options.get(key) or choices[0]
        return value if value in choices else choices[0]

    def _review_source(self, camera):
        """Retain automatic watching for uniquely bound cameras on the legacy review downloader's server."""
        from .frigate_source import camera_source, topic_entry

        entries = self.hass.config_entries.async_entries("frigate")
        if len(entries) <= 1:
            return True
        entry = topic_entry(self.hass, f"{frigate_prefix(self.hass)}/reviews", "reviews")
        binding = camera_source(self.hass, camera)
        return bool(entry and binding and binding[0] == entry.entry_id and binding[1] == frigate_url(self.hass))

    def describes(self, camera: str | None) -> bool:
        """Frigate's own summaries of this camera reach clip watch at any time of day."""
        return bool(camera and not self._stopped and self.enabled and self.via == "mqtt"
                    and self._opt(CONF_CLIP_SOURCE, SOURCES) == "frigate" and self._opt(CONF_CLIP_WHEN, WHENS) == "always"
                    and camera.split(".", 1)[-1] in self.cameras() and self._review_source(camera))

    # ----- lifecycle ----------------------------------------------------------------------
    async def async_start(self) -> None:
        self._stopped = False
        self.items = (await self._store.async_load() or {}).get("items", [])
        self._prune()
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._occupancy))
        self._unsubs.append(async_track_time_change(self.hass, self._nightly, hour=4, minute=5, second=0))
        if self.hass.config_entries.async_entries("mqtt"):
            self.hass.async_create_background_task(self._subscribe(), "sentient clip watch: Frigate reviews")

    async def _subscribe(self) -> None:
        """Listen for Frigate's review messages once MQTT is up (in the background, so start-up isn't held)."""
        try:
            from homeassistant.components import mqtt

            if not await mqtt.async_wait_for_mqtt_client(self.hass) or self._stopped:
                return
            unsub = await mqtt.async_subscribe(self.hass, f"{frigate_prefix(self.hass)}/reviews", self._message)
            if self._stopped:
                unsub()
                return
            self._unsubs.append(unsub)
            self.via = "mqtt"
        except Exception as err:  # noqa: BLE001 - the occupancy sensors still work
            _LOGGER.debug("Sentient couldn't listen for Frigate reviews: %s", err)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        self.invalidate()
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def invalidate(self) -> None:
        """Late results and queued notifications cannot repopulate forgotten data."""
        self._generation += 1
        self._post_alert_reviews.clear()
        while self._waiting:
            self._waiting.popitem()[1]()
        # after the caller has finished (a forget trims the list straight after this): the summaries sensor redraws
        self.hass.loop.call_soon(self._changed)

    @callback
    def _changed(self) -> None:
        from .const import EVENT_CLIP_WATCHED

        self.hass.bus.async_fire(EVENT_CLIP_WATCHED, {})

    def _stamp(self) -> tuple:
        rt = self._rt()
        speech = getattr(rt, "speech", None)
        return (self._generation, id(self.options), getattr(speech, "_privacy_generation", 0),
                getattr(speech, "_guest_generation", 0), getattr(speech, "guest_mode", False),
                getattr(getattr(rt, "ai", None), "_generation", 0))

    @callback
    def _nightly(self, _now: datetime) -> None:
        if self._prune():
            self._save()

    def _prune(self) -> bool:
        days = int(float(self.options.get(CONF_CLIP_DAYS) or 7))
        cutoff = (dt_util.utcnow() - timedelta(days=days)).isoformat()
        before = len(self.items)
        self.items = [i for i in self.items if i.get("time", "") >= cutoff][:300]
        return len(self.items) != before

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"items": self.items}, 5)

    # ----- what starts a watch ------------------------------------------------------------
    def wanted(self, review: dict[str, Any]) -> str | None:
        """None if this review should be watched, else why not."""
        if self._stopped or not self.enabled:
            return "off"
        if review.get("camera") not in self.cameras():
            return "camera"
        data = review.get("data") or {}
        scope = self._opt(CONF_CLIP_SCOPE, SCOPES)
        if scope == "alerts" and review.get("severity") != "alert":
            return "not an alert"
        if scope == "zones" and not data.get("zones"):
            return "not in a zone"
        when = self._opt(CONF_CLIP_WHEN, WHENS)
        if when != "always" and (rt := self._rt()) is not None:
            quiet = rt.speech.quiet_hours_now()
            away = rt.away.everyone_away()
            if not {"quiet": quiet, "away": away, "quiet_or_away": quiet or away}[when]:
                return "not the chosen time"
        return None

    def _skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1

    @callback
    def _message(self, msg: Any) -> None:
        try:
            payload = json.loads(msg.payload)
        except (TypeError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        kind, review = payload.get("type"), payload.get("after") or {}
        if not isinstance(review, dict) or not isinstance(review.get("data", {}), dict):
            return
        from .frigate_source import camera_source, local_camera, origin, topic_entry

        if len(self.hass.config_entries.async_entries("frigate")) > 1:

            entry = topic_entry(self.hass, getattr(msg, "topic", None), "reviews")
            if entry is None or not isinstance(review.get("camera"), str):
                return
            camera = local_camera(self.hass, entry, review["camera"])
            binding = camera_source(self.hass, camera)
            if not binding or binding[0] != entry.entry_id or binding[2] != review["camera"] or not self._review_source(camera):
                return
            review = {**review, "camera": camera}
        if binding := camera_source(self.hass, str(review.get("camera") or "")):
            review = {**review, "_sentient_origin": origin(binding)}
        source = self._opt(CONF_CLIP_SOURCE, SOURCES)
        if source == "frigate":
            if kind in {"update", "genai", "end"}:
                self._forget_conflicting_post_alert_review(review, self._post_alert_signature(review, binding))
            self._expect_summary(kind, review)
        if (kind == "end" and source == "sentient") or (kind == "genai" and source == "frigate"):
            if why := self.wanted(review):
                if why != "off":
                    self._skip(why)
                return
            self.hass.async_create_task(self.async_watch(review, frigate_summary=kind == "genai"), eager_start=False)

    @callback
    def _expect_summary(self, kind: Any, review: dict[str, Any]) -> None:
        """An alert has ended: give Frigate's summary time to come, then watch the clip here if it hasn't.

        Alerts only: Frigate doesn't describe its lesser detections unless told to, so none are missing there."""
        rid = review.get("id")
        if not isinstance(rid, str) or not rid:
            return
        if kind == "genai" and _summary(review):
            if cancel := self._waiting.pop(rid, None):
                cancel()
            return
        if (kind != "end" or rid in self._waiting or not self.options.get(CONF_CLIP_COVER)
                or review.get("severity") != "alert" or self.wanted(review)):
            return

        stamp = self._stamp()

        @callback
        def missing(_now: datetime) -> None:
            self._waiting.pop(rid, None)
            self.hass.async_create_task(self._cover_missing(review, stamp), eager_start=False)

        self._waiting[rid] = async_call_later(self.hass, COVER_AFTER, missing)

    async def _cover_missing(self, review: dict[str, Any], stamp: tuple) -> None:
        """Recover a completed Frigate summary if only its MQTT message was missed."""
        from urllib.parse import quote

        from .security_events import safe_id
        from .frigate_source import camera_source, origin

        camera = str(review.get("camera") or "")
        binding = camera_source(self.hass, camera)
        claimed = review.get("_sentient_origin")
        def current() -> bool:
            return ((claimed is None or claimed == origin(binding)) and camera_source(self.hass, camera) == binding
                    and stamp == self._stamp() and self._opt(CONF_CLIP_SOURCE, SOURCES) == "frigate"
                    and self.options.get(CONF_CLIP_COVER) and self.wanted(review) is None)

        if not current():
            return
        data = review.get("data") or {}
        detections = data.get("detections") if isinstance(data, dict) else None
        review_id = review.get("id")
        url = frigate_url(self.hass)
        upstream = binding[2] if binding else review.get("camera")

        def matches(found: Any) -> bool:
            found_data = found.get("data") if isinstance(found, dict) else None
            return (isinstance(found_data, dict) and review.get("end_time") is not None
                    and found.get("id") == review_id and found.get("camera") == upstream
                    and found.get("severity") == review.get("severity")
                    and found.get("start_time") == review.get("start_time")
                    and found.get("end_time") == review.get("end_time")
                    and found_data.get("detections") == detections
                    and found_data.get("zones") == data.get("zones")
                    and found_data.get("objects") == data.get("objects")
                    and bool(_summary(found)))

        if (url and self.hass.config_entries.async_entries("frigate") and self._review_source(str(review.get("camera") or ""))
                and safe_id(review_id) and isinstance(detections, list) and detections
                and all(safe_id(event) for event in detections)):
            # Keep the existing event endpoint for older Frigate versions, but a tracked object may
            # belong to a different review. Try the exact review ID before spending on a second vision
            # request. Both local reads share the same short deadline; neither fetches any footage.
            paths = (("event", f"/api/review/event/{quote(detections[0], safe='')}"),
                     ("review", f"/api/review/{quote(review_id, safe='')}"))
            recovered = None
            try:
                async with asyncio.timeout(COVER_LOOKUP_TIMEOUT):
                    for method, path in paths:
                        if not current():
                            return
                        try:
                            async with async_get_clientsession(self.hass).get(f"{url}{path}") as resp:
                                found = await resp.json() if resp.status == 200 else None
                        except Exception as err:  # noqa: BLE001 - try the other local endpoint if available
                            _LOGGER.debug("Sentient couldn't read Frigate's review summary: %s", err)
                            continue
                        if matches(found):
                            recovered = method, found
                            break
            except Exception as err:  # noqa: BLE001 - ordinary cover still works if metadata is unavailable
                _LOGGER.debug("Sentient couldn't recover Frigate's review summary: %s", err)
            if recovered and current():
                method, found = recovered
                result = await self.async_watch({**found, "camera": review["camera"], "_sentient_origin": claimed}, frigate_summary=True, cover=True)
                if result.get("recorded"):
                    self.recovered_summaries[method] += 1
                return
        if current():
            await self.async_watch(review, cover=True)

    @callback
    def _occupancy(self, event: Event) -> None:
        """Without MQTT, find the recording that overlaps a chosen camera's person occupancy."""
        if self._stopped or self.via == "mqtt" or not self.enabled:
            return
        if self._opt(CONF_CLIP_SOURCE, SOURCES) != "sentient":
            return  # Frigate's own summaries arrive only on its review topic
        entity = event.data.get("entity_id", "")
        if not entity.endswith("_person_occupancy"):
            return
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if old is None or new is None or old.state != "on" or new.state != "off":
            return
        camera = entity.removeprefix("binary_sensor.").removesuffix("_person_occupancy")
        if camera in self.cameras():
            self.hass.async_create_task(
                self._from_occupancy(camera, old.last_changed.timestamp(), new.last_changed.timestamp()),
                eager_start=False,
            )

    async def _from_occupancy(self, camera: str, began: float, ended: float) -> None:
        from .security_events import normal_event

        stamp = self._stamp()
        if self._stopped or not self.enabled or camera not in self.cameras() or not self._review_source(camera):
            return
        url = frigate_url(self.hass)
        if not url:
            return
        from .frigate_source import camera_source, origin
        binding = camera_source(self.hass, camera)
        upstream = binding[2] if binding else camera
        after, before = began - OCCUPANCY_START_SLOP, ended + 3
        params = {"cameras": upstream, "labels": "person", "has_clip": "1",
                  "after": str(int(after)), "before": str(int(before)), "limit": "20"}
        try:
            async with asyncio.timeout(15):
                async with async_get_clientsession(self.hass).get(f"{url}/api/events", params=params) as resp:
                    records = await resp.json() if resp.status == 200 else []
        except Exception as err:  # noqa: BLE001 - an unavailable recording should not affect camera security
            _LOGGER.debug("Clip watch could not read events for %s: %s", camera, err)
            return
        if not isinstance(records, list) or stamp != self._stamp() or self._stopped or camera_source(self.hass, camera) != binding:
            return
        found = {}
        for record in records:
            event = normal_event(record)
            if (event and event["camera"] == upstream and event["label"] == "person"
                    and record.get("has_clip") is not False and after <= event["start"] <= before
                    and (event["end"] is None or event["end"] >= began - 2)):
                found[event["id"]] = event
        if len(found) != 1:
            _LOGGER.debug("Clip watch found %s matching person events for %s", len(found), camera)
            return
        ev = next(iter(found.values()))
        review = {"id": ev["id"], "camera": camera, "start_time": ev["start"], "end_time": ev["end"],
                  "_sentient_origin": origin(binding),
                  "severity": "alert" if ev["zones"] else "detection",
                  "data": {"detections": [ev["id"]], "zones": ev["zones"], "objects": [ev["label"]]}}
        if why := self.wanted(review):
            self._skip(why)
            return
        await self.async_watch(review)

    def _post_alert_signature(self, review, binding):
        """The narrow upstream review scope that can replace background enrichment."""
        from .frigate_source import origin
        from .security_events import safe_id

        if not binding or len(self.hass.config_entries.async_entries("frigate")) != 1:
            return None
        data = review.get("data") or {}
        meta = data.get("metadata") or {}
        if not isinstance(meta, dict):
            return None
        start, end = finite_float(review.get("start_time")), finite_float(review.get("end_time"))
        events, zones, objects = (data.get(key) for key in ("detections", "zones", "objects"))
        summary = meta.get("shortSummary")
        # An accepted shortSummary is Frigate's inference, not a new clip look.
        # Do not use a title, a grouped review, identity-bearing context or a
        # threatening/uncertain review as a substitute for further investigation.
        if (review.get("_sentient_origin") != origin(binding) or not safe_id(review.get("id"))
                or review.get("severity") != "alert"
                or start is None or end is None or not 0 < start < end <= dt_util.utcnow().timestamp()
                or not MIN_SECONDS <= end - start <= MAX_SECONDS
                or not isinstance(events, list) or len(events) != 1 or not safe_id(events[0])
                or not isinstance(zones, list) or len(zones) > 12 or not all(
                    isinstance(z, str) and 0 < len(z) <= 100 for z in zones)
                or len(set(zones)) != len(zones)
                or objects != ["person"] or data.get("sub_labels")
                or not isinstance(summary, str) or not 0 < len(summary.strip()) <= 800
                or POST_ALERT_UNCERTAIN.search(summary)
                or type(meta.get("potential_threat_level")) not in (int, float)
                or finite_float(meta.get("potential_threat_level")) != 0
                or sort_note(summary, 0, objects) not in {"delivery", "passer-by"}):
            return None
        return (events[0], review["id"], review["camera"], origin(binding), start, end,
                tuple(sorted(zones)), summary.strip().rstrip(".") + ".")

    def _prune_post_alert_reviews(self):
        now = dt_util.utcnow()
        self._post_alert_reviews = {
            event: proof for event, proof in self._post_alert_reviews.items()
            if timedelta(0) <= now - proof.accepted < POST_ALERT_REVIEW_AGE and proof.stamp == self._stamp()
        }

    def _forget_conflicting_post_alert_review(self, review, signature):
        # A later conflicting report (even one held by the ordinary cooldown)
        # must not leave an old benign review eligible for reuse.
        events = (review.get("data") or {}).get("detections")
        # The review itself may have lost or replaced the original detection.
        # A partial/corrected update cannot leave that old proof eligible. Scope
        # the invalidation to the same camera and source: independent reviews
        # can have identical IDs, especially after a server change.
        review_id = review.get("id")
        camera, source = review.get("camera"), review.get("_sentient_origin")
        if not source:
            return
        for event, proof in list(self._post_alert_reviews.items()):
            if (proof.signature[2:4] == (camera, source)
                    and (proof.signature[1] == review_id or (isinstance(events, list) and event in events))
                    and proof.signature != signature):
                self._post_alert_reviews.pop(event, None)

    def _remember_post_alert_review(self, signature, item, stamp):
        from .security_events import CONF_EVENT_EVIDENCE
        from .selftest import ACTIVE

        rt = self._rt()
        events = getattr(rt, "security_events", None)
        shared = getattr(rt, "clip_analysis", None)
        if (signature and not ACTIVE.get() and events is not None and events.on(CONF_EVENT_EVIDENCE)
                and shared is not None and shared.enabled and not self.options.get(CONF_CLIP_WHOSE)
                and self._opt(CONF_CLIP_SOURCE, SOURCES) == "frigate"
                and not rt.speech.guest_mode and stamp == self._stamp()
                and item.get("summary") == signature[-1] and not item.get("whose")):
            self._prune_post_alert_reviews()
            event = signature[0]
            self._post_alert_reviews[event] = _PostAlertReview(signature, stamp, events.stamp(),
                                                               shared.stamp(), dt_util.utcnow(), item)
            while len(self._post_alert_reviews) > POST_ALERT_REVIEW_KEEP:
                self._post_alert_reviews.pop(next(iter(self._post_alert_reviews)))

    def post_alert_summary(self, camera, event_id, since):
        """Reuse only accepted exact completed Frigate review inference, not clip evidence.

        No new metadata or media request. Unknown scope always goes through the
        existing clip review instead, and this path never authorises an alert or
        suppresses its initial notification.
        """
        from .frigate_source import camera_source, origin
        from .security_events import CONF_EVENT_EVIDENCE, safe_id
        from .selftest import ACTIVE

        rt = self._rt()
        events = getattr(rt, "security_events", None)
        shared = getattr(rt, "clip_analysis", None)
        if (ACTIVE.get() or not safe_id(event_id) or not self.enabled or self._stopped
                or self._opt(CONF_CLIP_SOURCE, SOURCES) != "frigate" or self.options.get(CONF_CLIP_WHOSE)
                or events is None or not events.on(CONF_EVENT_EVIDENCE) or shared is None or not shared.enabled
                or rt.speech.guest_mode or len(self.hass.config_entries.async_entries("frigate")) != 1):
            return None
        self._prune_post_alert_reviews()
        proof = self._post_alert_reviews.get(event_id)
        if proof is None or proof.event_stamp != events.stamp() or proof.share_stamp != shared.stamp():
            return None
        event, review_id, where, source, start, end, zones, summary = proof.signature
        camera = camera.removeprefix("camera.")
        binding = camera_source(self.hass, camera)
        row = events.items.get(event_id)
        if (event != event_id or where != camera or camera not in self.cameras()
                or not binding or origin(binding) != source or start < since
                or dt_util.utcnow().timestamp() - end > POST_ALERT_REVIEW_AGE.total_seconds()
                or self.wanted({"camera": camera, "severity": "alert", "data": {"zones": list(zones)}})
                or not any(item is proof.item for item in self.items)
                or proof.item.get("review") != review_id or proof.item.get("summary") != summary
                or not row or row.get("has_clip") is not True or row.get("camera") != camera
                or row.get("origin") != source or row.get("start") != start or row.get("end") != end
                or row.get("label") != "person" or tuple(sorted(row.get("zones") or [])) != zones
                or not events.in_scope(row) or events.hidden_zones(camera).intersection(zones)
                or row.get("feedback")):
            return None
        self._skip("post_alert_summary_reused")
        return summary

    # ----- watching -----------------------------------------------------------------------
    async def async_watch(self, review: dict[str, Any], frigate_summary: bool = False, force: bool = False,
                          cover: bool = False) -> dict[str, Any]:
        """Write down what happened in one review: from Frigate's summary, or by watching the clip here.

        `cover` stands in for a Frigate summary that never came. It keeps its own pause, so it never holds up the
        next note Frigate does write."""
        if not isinstance(review, dict) or not isinstance(review.get("data") or {}, dict):
            return {"error": "invalid clip metadata"}
        from .frigate_source import camera_source, origin

        stamp = self._stamp()
        camera = str(review.get("camera") or "")
        if not self._review_source(camera):
            return {"skipped": "Frigate review source is ambiguous"}
        binding = camera_source(self.hass, camera)
        claimed = review.get("_sentient_origin")
        post_alert_signature = self._post_alert_signature(review, binding) if frigate_summary else None
        if frigate_summary:
            self._forget_conflicting_post_alert_review(review, post_alert_signature)

        def current() -> bool:
            return ((claimed is None or claimed == origin(binding)) and not self._stopped and self.enabled and stamp == self._stamp()
                    and camera in self.cameras() and self._review_source(camera) and camera_source(self.hass, camera) == binding
                    and (force or self.wanted(review) is None)
                    and (not cover or bool(self.options.get(CONF_CLIP_COVER))))

        if not current():
            return {"skipped": "clip watch is no longer active for this camera"}
        if camera in self._busy:
            self._skip("already running")
            return {"skipped": "already running"}
        now = dt_util.utcnow()
        key = (camera, review.get("id"))
        # a door visit waiting for Frigate's description gets it however soon it follows another note
        visitors = getattr(self._rt(), "visitors", None)
        awaited = (frigate_summary or cover) and visitors is not None and visitors.awaiting(camera)
        last = (self._covered if cover else self._last).get(camera)
        if not force and not awaited and last and now - last < COOLDOWN:
            self._skip("cooldown")
            return {"skipped": "cooldown"}
        if review.get("id") and any(i.get("review") == review["id"] and i.get("camera") == camera for i in self.items) or key in self._sorting:
            self._skip("already watched")
            return {"skipped": "already watched"}
        start = finite_float(review.get("start_time"))
        end = finite_float(review.get("end_time")) if review.get("end_time") is not None else None
        if start is None or start <= 0 or (review.get("end_time") is not None and end is None):
            return {"error": "invalid clip times"}
        end = end or start + 10
        try:
            dt_util.utc_from_timestamp(start)
            dt_util.utc_from_timestamp(end)
        except (ValueError, OverflowError, OSError):
            return {"error": "invalid clip times"}
        if end < start:
            return {"error": "invalid clip times"}
        if end - start < MIN_SECONDS and not force:
            self._skip("too short")
            return {"skipped": "too short"}
        end = min(end, start + MAX_SECONDS)
        data = review.get("data") or {}
        if not isinstance(data, dict):
            return {"error": "invalid clip metadata"}
        detections = data.get("detections") or []
        if not isinstance(detections, list):
            return {"error": "invalid clip metadata"}
        from .security_events import safe_id

        # A grouped review describes a camera/time span, not the first
        # detection's clip or identity. Keep its own review ID for dedup.
        event_bound = len(detections) == 1 and safe_id(detections[0])
        event = detections[0] if event_bound else None
        rt = self._rt()
        if frigate_summary:
            meta = data.get("metadata") or {}
            if not isinstance(meta, dict):
                return {"error": "invalid clip metadata"}
            if not (summary := _summary(review)):
                return {"skipped": "no Frigate summary"}
            threat = finite_float(meta.get("potential_threat_level"))
            objects = data.get("objects")
            kind = sort_note(summary, threat, objects if isinstance(objects, list) else [])
            answer = {"summary": summary, "kind": kind or "visitor", "worth": kind == "suspicious",
                      "threat": int(min(max(threat, 0), 2)) if threat is not None else None}
            if kind is None or (kind == "suspicious" and threat < 2):
                self._sorting.add(key)
                try:
                    answer.update(await self._second_look(camera, start, end, event, summary, kind, current, now,
                                                          alone=event_bound))
                finally:
                    self._sorting.discard(key)
        else:
            if cover:
                self._covered[camera] = now
                self._sorting.add(key)  # a summary that comes this late isn't written down as well
            else:
                self._last[camera] = now
                self._busy.add(camera)
            try:
                shared = getattr(rt, "clip_analysis", None)
                metadata = None
                if shared is not None and shared.enabled and event and len(detections) == 1:
                    metadata = await rt.security_events.async_event(camera, event)
                if not current():
                    return {"skipped": "clip watch context changed"}
                limited = False

                async def produce(a=start, b=end):
                    nonlocal limited
                    if not current():
                        return None
                    if rt is not None and not rt.watches.spend("clip watch", force=force):
                        limited = True
                        self._skip("budget")
                        return None
                    return await self._ask_ai(camera, a, b, event, current, **({} if event_bound else {"identity": False}))

                if metadata and metadata["end"] is not None:
                    from .clip_analysis import language_profile

                    a, b = metadata["start"], min(metadata["end"], metadata["start"] + MAX_SECONDS)
                    answer = await shared.analyse(camera, event, a, b, self.options.get(CONF_AI_TASK_ENTITY),
                                                  "household" if self.options.get(CONF_CLIP_WHOSE) else "neutral",
                                                  lambda: produce(a, b), source=binding,
                                                  language=language_profile(self.hass, self.options))
                    start = a
                else:
                    answer = await produce()
                if limited:
                    return {"skipped": "today's clip allowance is used up"}
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Sentient couldn't watch a clip from %s: %s", camera, err)
                return {"error": str(err)}
            finally:
                if cover:
                    self._sorting.discard(key)
                else:
                    self._busy.discard(camera)
        if not current():
            return {"skipped": "clip watch context changed"}
        if not cover:
            self._last[camera] = now
        if not isinstance(answer, dict) or not isinstance(answer.get("summary"), str) or not answer["summary"].strip():
            return {"error": "no answer"}
        result = self._record(camera, start, event, review.get("id"), answer, event_bound=event_bound, cover=cover and not frigate_summary)
        if post_alert_signature and not force:
            self._remember_post_alert_review(post_alert_signature, result["recorded"], stamp)
        return result

    async def _second_look(self, camera: str, start: float, end: float, event: str | None, note: str,
                           kind: str | None, current: Callable[[], bool], now: datetime, *, alone: bool) -> dict[str, Any]:
        """One AI look at a clip whose note doesn't say who or what it was: what to change in the note, or {}.

        Any trouble (off, no allowance left, no clip, no answer in time) leaves Frigate's note as it was."""
        rt = self._rt()
        if not self.options.get(CONF_CLIP_SECOND_LOOK) or rt is None:
            return {}
        if (last := self._looked.get(camera)) and now - last < SECOND_LOOK_GAP:
            return {}
        if not rt.watches.spend("clip watch"):
            self._skip("budget")
            return {}
        self._looked[camera] = now
        try:
            async with asyncio.timeout(SECOND_LOOK_WITHIN):
                seen = await self._ask_ai(camera, start, end, event, current, note=note,
                                          **({} if alone else {"identity": False}))
        except Exception as err:  # noqa: BLE001 - the note stands without it
            _LOGGER.debug("Sentient couldn't take a second look at %s: %s", camera, err)
            return {}
        if not isinstance(seen, dict) or seen.get("kind") not in KINDS:
            return {}
        if alone and seen.get("whose"):
            if kind == "suspicious" and not (seen.get("recognised") and alone):
                return {"whose": seen["whose"]}  # a look alone, or someone with them: the warning stands
            return {"kind": "household", "whose": seen["whose"], "worth": False}
        if kind == "suspicious":  # a stranger Frigate warned about stays that way, unless it was plainly a delivery
            return {"kind": "delivery", "worth": seen.get("worth") is True} if seen["kind"] == "delivery" else {}
        return {"kind": seen["kind"], "worth": seen["kind"] == "suspicious" or seen.get("worth") is True}

    async def _download(self, path: str, name: str, refuse: tuple[bytes, ...] = ()) -> str | None:
        """Fetch bounded media, returning its media-source id or None if unavailable.

        Raise UnsupportedCodec only when the downloaded bytes match a refused codec.
        """
        url, local = frigate_url(self.hass), (self.hass.config.media_dirs or {}).get("local")
        if not url or not local:
            return None
        async with asyncio.timeout(60):
            async with async_get_clientsession(self.hass).get(f"{url}{path}") as resp:
                if resp.status != 200:
                    return None
                body = await read_media(resp, MAX_BYTES)
        if not body:
            return None
        if any(r in body[:400_000] for r in refuse):
            raise UnsupportedCodec("The clip uses a refused codec")

        def write() -> None:
            folder = Path(local) / "sentient"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(body)

        await self.hass.async_add_executor_job(write)
        return f"media-source://media_source/local/sentient/{name}"

    async def _remove(self, name: str) -> None:
        local = (self.hass.config.media_dirs or {}).get("local")
        if local:
            await self.hass.async_add_executor_job(lambda: (Path(local) / "sentient" / name).unlink(missing_ok=True))

    def looks(self) -> dict[str, str]:
        """'Sam: red cycling helmet and a yellow coat' lines -> {name: look}."""
        out = {}
        for line in str(self.options.get(CONF_CLIP_LOOKS) or "").splitlines():
            name, _, look = line.partition(":")
            if name.strip() and look.strip():
                out[name.strip()] = look.strip()
        return out

    async def _faces(self) -> dict[str, list[str]]:
        """Frigate's face library, for the people chosen in the settings: {name: photo files}."""
        url = frigate_url(self.hass)
        if not url:
            return {}
        async with asyncio.timeout(15):
            resp = await async_get_clientsession(self.hass).get(f"{url}/api/faces")
            faces = await resp.json() if resp.status == 200 else {}
        chosen = {_plain(p) for p in self.options.get(CONF_FACE_PEOPLE) or [] if p.strip()}
        return {name: files for name, files in sorted((faces or {}).items())
                if name != "train" and files and (not chosen or _plain(name) in chosen)}

    async def _references(self, faces: dict[str, list[str]]) -> list[tuple[str, str]]:
        """One face photo per household member from Frigate's face library: [(name, media id)]."""
        from .members import active

        out = []
        for name, files in faces.items():
            if (people := active(self.hass)) is not None and not people.may_send_face(name):
                continue  # their profile doesn't allow the photo to go to the AI, or they have none
            safe = re.sub(r"[^\w-]", "", name)
            media = await self._download(f"/clips/faces/{name}/{sorted(files)[-1]}", f"face_{safe}.webp")
            if media:
                out.append((name.replace("_", " "), media))
            if len(out) >= 6:
                break
        return out

    async def _recognised(self, event: str | None, faces: dict[str, list[str]]) -> str | None:
        """The household member Frigate's own face recognition named in this event, if any. Nothing leaves the house."""
        from .members import active

        url = frigate_url(self.hass)
        if not url or not event or not faces:
            return None
        try:
            async with asyncio.timeout(15):
                resp = await async_get_clientsession(self.hass).get(f"{url}/api/events/{event}")
                found = await resp.json() if resp.status == 200 else {}
        except Exception as err:  # noqa: BLE001 - then nobody is named from their face
            _LOGGER.debug("Sentient couldn't read who Frigate recognised in %s: %s", event, err)
            return None
        label = found.get("sub_label") if isinstance(found, dict) else None
        if not isinstance(label, str):
            return None
        name = next((n for n in faces if _plain(n) == _plain(label)), None)  # a sub-label can also be a courier's logo
        if name is None or ((people := active(self.hass)) is not None and not people.has_face(name)):
            return None
        return name.replace("_", " ")

    async def _video(self, camera: str, start: float, end: float, name: str) -> str | None:
        """The recording as H.264 the AI can read. Cameras that record H.265 get Frigate's own preview of the
        same moments instead (small, already H.264 — no converting here, so no load on Home Assistant)."""
        from .frigate_source import camera_source

        binding = camera_source(self.hass, camera)
        if not self._review_source(camera):
            return None
        upstream = binding[2] if binding else camera
        span = f"/api/{upstream}/start/{int(start)}/end/{int(end) + 1}"
        if camera not in self.hevc:
            try:
                return await self._download(f"{span}/clip.mp4", name, refuse=HEVC)
            except UnsupportedCodec:
                self.hevc.add(camera)
        return await self._download(f"{span}/preview.mp4", name)

    async def _ask_ai(self, camera: str, start: float, end: float, event: str | None = None,
                      current: Callable[[], bool] | None = None, *, identity: bool | None = None,
                      provider: str | None = None, note: str | None = None) -> dict[str, Any] | None:
        # Unique files avoid an old reload deleting media prepared by a new runtime.
        name = f"clipwatch_{camera}_{uuid.uuid4().hex}.mp4"
        keep = bool(self.options.get(CONF_CLIP_KEEP))
        try:
            return await self._analyse_clip(camera, start, end, event, name, current, identity, provider, note)
        finally:
            if not (keep and self.options.get(CONF_CLIP_KEEP)) or (current is not None and not current()):
                await self._remove(name)
                await self._remove(name.removesuffix(".mp4") + ".webp")

    async def _analyse_clip(self, camera: str, start: float, end: float, event: str | None, name: str,
                            current: Callable[[], bool] | None, identity: bool | None = None,
                            provider: str | None = None, note: str | None = None) -> dict[str, Any] | None:
        media = await self._video(camera, start, end, name)
        if current is not None and not current():
            return None
        if media is None:
            raise RuntimeError("the clip isn't available")
        attachments = [{"media_content_id": media, "media_content_type": "video/mp4"}]
        if camera in self.hevc and event:  # the preview is small: add Frigate's best full-size still of it
            still = await self._download(f"/api/events/{event}/snapshot-clean.webp", name.removesuffix(".mp4") + ".webp")
            if still:
                attachments.append({"media_content_id": still, "media_content_type": "image/webp"})
        structure: dict[str, Any] = {
            "summary": {"description": "One short sentence: what the person, animal or vehicle did", "required": True,
                        "selector": {"text": {}}},
            "kind": {"description": "What it was", "required": True,
                     "selector": {"select": {"options": KINDS}}},
            "worth": {"description": "Worth the household knowing about (not just someone passing)", "required": True,
                      "selector": {"boolean": {}}},
        }
        instructions = (
            f"This is a short home security clip from the {pretty(camera).lower()} camera. In one short sentence, say "
            "what actually happened — e.g. 'A delivery driver left a parcel by the door and went.' or 'A man walked "
            "a dog past the gate.' Describe clothing and actions only. Never guess a stranger's name; no camera names, "
            "IDs or times. 'suspicious' is only for someone trying doors, looking into windows or cars, or lingering "
            "for no clear reason. For someone by a vehicle, use the sequence of frames to distinguish entering "
            "from exiting. If that movement isn't clearly visible, describe the person by the vehicle and leave "
            "the direction unspecified. A still image alone cannot establish the direction.")
        if note:
            instructions += (f" Another system described it as: \"{note[:400]}\" Check who or what it really was: "
                             "'delivery' for post, leaflets, parcels or food brought to the house, 'passer-by' for "
                             "someone who never came in, 'household' only for someone who plainly lives there.")
        plain = (instructions, dict(structure))  # the video on its own, if the extras are refused
        if len(attachments) > 1:
            instructions += " The clip is a small preview; a full-size still of the clearest moment follows it."
        refs: list[tuple[str, str]] = []
        recognised: str | None = None
        use_identity = self.options.get(CONF_CLIP_WHOSE) if identity is None else identity
        looks = self.looks() if use_identity else {}
        if use_identity:
            try:
                faces = await self._faces()
                recognised = await self._recognised(event, faces)
                refs = await self._references(faces)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Sentient couldn't check the household's faces: %s", err)
        names = list(dict.fromkeys([n for n, _ in refs] + list(looks)))
        if names:
            attachments += [{"media_content_id": m, "media_content_type": "image/webp"} for _, m in refs]
            if refs:
                instructions += (" Then come reference face photos of the household, in this order: "
                                 + ", ".join(n for n, _ in refs) + ".")
            if looks:
                instructions += " How household members often look when their face can't be seen: " + "; ".join(
                    f"{n} — {d}" for n, d in looks.items()) + "."
            rt = self._rt()
            seen = rt.faces.recent(2) if rt is not None else []
            if seen:
                instructions += " Earlier camera sightings are context, not evidence of who's in this clip: " + "; ".join(
                    f"{s['name']} at the {s['camera'].lower()} {s['time']}" for s in seen[:4]) + "."
            instructions += (" Set 'whose' to one of " + ", ".join(names) + " only if the person is clearly them, and "
                             "'known_by' to how you know: 'face' only when the front of their face is in plain view and "
                             "matches their photo, 'look' only when everything in their usual look above can be seen. A "
                             "hood, a turned head or similar hair or build proves nothing. Most callers are strangers: "
                             "otherwise leave 'whose' empty. Never guess.")
            structure["whose"] = {"description": "Household member's name if clearly them, else empty",
                                  "required": False, "selector": {"text": {}}}
            structure["known_by"] = {"description": "How you know it's them, if you named someone", "required": False,
                                     "selector": {"select": {"options": ["face", "look"]}}}
        if (lines := sightlines(self.options)) and (covers := lines.covers(f"camera.{camera.removeprefix('camera.')}")):
            instructions += f" The household's plan says this camera covers: {covers}. Use those names for places you can see."
        from .clip_analysis import language_profile

        wording = language_profile(self.hass, self.options)
        instructions += wording[0]
        data: dict[str, Any] = {"task_name": "Sentient: clip watch", "instructions": instructions,
                                "structure": structure, "attachments": attachments}
        if ai := provider or self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai
        if current is not None and not current():
            return None
        from .ai import gate
        from .selftest import ACTIVE

        owner = gate(self.hass)
        # The gate may transparently fall back to its backup. Only certify
        # this as the selected provider's analysis when no backup completed
        # during the call. Concurrent backups or a day rollover conservatively
        # prevent reuse rather than guessing which provider answered.
        before = (owner.day, owner.backup_today, owner._generation) if owner is not None else None
        try:
            response = await async_generate(self.hass, data)
        except Exception:  # noqa: BLE001 - an extra picture the AI won't take: try the clip alone once
            if len(attachments) == 1 or (current is not None and not current()):
                raise
            names = []
            data.update(instructions=plain[0], structure=plain[1], attachments=attachments[:1])
            response = await async_generate(self.hass, data)
        answer = (response or {}).get("data")
        if not isinstance(answer, dict):
            return {"summary": str(answer or ""), "kind": "visitor", "worth": False}
        whose = str(answer.get("whose") or "").strip()
        named = next((n for n in names if n.lower() == whose.lower()), None)
        if named and named != recognised and not (answer.get("known_by") == "look" and named in looks):
            named = None  # the AI matched a face Frigate didn't: a stranger until shown otherwise
            if answer.get("kind") == "household":
                answer["kind"] = "visitor"
        answer["recognised"] = recognised is not None
        answer["whose"] = recognised or named
        # For exact generic-question reuse, record the actual media/schema
        # path. A small HEVC preview or unstructured answer is not interchangeable
        # with a full event clip, even though the ordinary review can use it.
        selected_provider = (owner is not None and owner is gate(self.hass) and data.get("entity_id")
                             and before == (owner.day, owner.backup_today, owner._generation))
        answer["_full_neutral"] = (bool(selected_provider) and not ACTIVE.get()
                                   and wording == language_profile(self.hass, self.options)
                                   and not use_identity and not note and camera not in self.hevc
                                   and len(attachments) == 1
                                   and isinstance(answer.get("summary"), str)
                                   and 0 < len(answer["summary"].strip()) <= 1200
                                   and isinstance(answer.get("kind"), str) and answer["kind"] in KINDS
                                   and type(answer.get("worth")) is bool)
        if answer["_full_neutral"]:
            answer["_clip_provider"] = data["entity_id"]
            answer["_clip_language"] = wording
        return answer

    # ----- results ------------------------------------------------------------------------
    def _record(self, camera: str, start: float, event: str | None, review_id: str | None,
                answer: dict[str, Any], *, event_bound: bool = True, cover: bool = False) -> dict[str, Any]:
        from .frigate_source import camera_source, origin
        from .security_events import safe_id

        when = dt_util.utc_from_timestamp(start) if start else dt_util.utcnow()
        kind = answer.get("kind") if answer.get("kind") in KINDS else "visitor"
        summary = str(answer.get("summary")).strip().rstrip(".") + "."
        item = {"time": when.isoformat(), "camera": camera, "summary": summary, "kind": kind,
                "worth": answer.get("worth") is True, "whose": answer.get("whose") if event_bound else None,
                "event": event if event_bound else None, "review": review_id, "event_bound": event_bound}
        event = exact_event_id(item)
        if binding := camera_source(self.hass, camera):
            item["origin"] = origin(binding)
        if cover:
            item["cover"] = True  # Sentient's own look: Frigate's summary never came
        if answer.get("threat") is not None:  # Frigate's own 0-2 threat level, from its review summary
            item["threat"] = answer["threat"]
        self.items.insert(0, item)
        self._prune()
        self._save()
        self._changed()
        local = dt_util.as_local(when).strftime("%H:%M")
        who = f" (probably {item['whose']})" if item.get("whose") else ""
        text = f"{pretty(camera)} {local} — {summary[0].lower() + summary[1:] if summary else ''}"
        if (rt := self._rt()) is not None:
            rt.timeline.add("clip", text + who, "clip watched", camera=camera, event=event)
            if getattr(rt, "incidents", None) is not None:
                rt.incidents.add(f"camera.{camera}", summary, "clip", evidence="inferred", when=when, event_id=event,
                                 **({"review_id": review_id} if event is None and safe_id(review_id) else {}))
            if getattr(rt, "security_events", None) is not None and event and event_bound:
                rt.security_events.analysis(event, camera, answer)
        self._notify(item, text + who)
        if rt is not None and (popups := getattr(rt, "popups", None)) is not None:
            popups.clip(item)
        if event and rt is not None and (visitors := getattr(rt, "visitors", None)) is not None:
            visitors.summary_arrived(item)  # a door visit waiting for Frigate's description of it
        return {"recorded": item}

    def _notify(self, item: dict[str, Any], text: str) -> None:
        mode = self._opt(CONF_CLIP_NOTIFY, NOTIFY)
        if mode == "off" or (mode == "worth" and not (item["worth"] or item["kind"] == "suspicious")) or (
                mode == "suspicious" and item["kind"] != "suspicious"):
            return
        apps = phone_apps(self.hass, self.options)
        if not apps:
            return
        persona = self.options.get(CONF_PERSONA) or DEFAULT_PERSONA
        data: dict[str, Any] = {"tag": f"sentient-clip-{item['camera']}"}
        if ev := exact_event_id(item):
            data["image"] = f"/api/frigate/notifications/{ev}/thumbnail.jpg"
            data["actions"] = [{"action": "URI", "title": "Play clip", "uri": clip_link(ev, item["camera"], None)}]
        msg = {"title": f"{persona} · {pretty(item['camera'])}", "message": text, "data": data}

        async def send() -> None:
            from .phrases import async_written, async_written_data

            msg.update(title=await async_written(self.hass, self.options, msg["title"]),
                       message=await async_written(self.hass, self.options, msg["message"]),
                       data=await async_written_data(self.hass, self.options, msg["data"]))
            for app in apps:
                if (self._stopped or not self.enabled or stamp != self._stamp()
                        or item["camera"] not in self.cameras()):
                    return
                payload = msg
                if event := exact_event_id(item):  # each phone gets the clip link its own system can play
                    action = {**msg["data"]["actions"][0], "uri": clip_link(event, item["camera"], app_platform(self.hass, app))}
                    payload = {**msg, "data": {**msg["data"], "actions": [action]}}
                try:
                    await self.hass.services.async_call("notify", app, payload, blocking=True)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Sentient couldn't send a clip notification to %s: %s", app, err)

        stamp = self._stamp()
        self.hass.async_create_task(send(), eager_start=False)

    def recent(self, camera: str | None = None, hours: float = 24) -> list[dict[str, Any]]:
        now = dt_util.utcnow()
        cutoff = now - timedelta(hours=hours)
        out = []
        for i in self.items:
            try:
                when = dt_util.parse_datetime(i.get("time", ""))
            except (TypeError, ValueError, OverflowError):
                continue
            if when is None or when.tzinfo is None or not cutoff <= when <= now:
                continue
            if camera is None or i["camera"] == camera:
                out.append((when, {**i, "local": dt_util.as_local(when).strftime("%a %H:%M")}))
        # Frigate can deliver an older review's description after a newer one.
        # Arrival order is not the order of the events themselves.
        return [row for _, row in sorted(out, key=lambda pair: pair[0], reverse=True)]

    def spoken_review(self, item):
        """Do not attach a retained summary to a different event or hidden scope."""
        camera = item["camera"]
        event = exact_event_id(item)
        events = getattr(self._rt(), "security_events", None)
        known = events.items.get(event) if events is not None and event else None
        if known is not None:
            moment = dt_util.parse_datetime(item["time"]).timestamp()
            start, end = finite_float(known.get("start")), finite_float(known.get("end"))
            same = (known.get("camera") == camera and known.get("origin") == item.get("origin")
                    and start is not None and 0 < start <= moment + 2
                    and end is not None and max(start, moment - 2) <= end <= dt_util.utcnow().timestamp())
            if not same:
                event, known = None, None
        if events is not None and (known is not None and not events.in_scope(known)
                                   or known is None and events.hidden_zones(camera)):
            # A review with unknown zone coverage is not proof it avoided a hidden zone.
            return None
        return {"when": item["local"], "what": item["summary"], "event_id": event,
                **({"probably": item["whose"]} if event and item.get("whose") else {})}

    def legacy_unbound_incident_keys(self):
        """Identify old public incident links known to be from a grouped review.

        Match the complete recorded tuple and current camera source. An exact
        single-event row with the same tuple takes precedence. Never guess
        provenance for old rows which predate the source/binding metadata.
        """
        from .frigate_source import camera_source, origin
        from .security_events import safe_id

        grouped, exact, sources = set(), set(), {}
        for item in self.items:
            camera, event = item.get("camera"), item.get("event")
            stamp, summary = item.get("time"), item.get("summary")
            if (not safe_id(camera) or not safe_id(event) or not isinstance(stamp, str)
                    or not isinstance(summary, str) or type(item.get("event_bound")) is not bool):
                continue
            if camera not in sources:
                sources[camera] = origin(camera_source(self.hass, camera))
            if not sources[camera] or item.get("origin") != sources[camera]:
                continue
            key = (f"camera.{camera}", stamp, event, summary[:600])
            (exact if item["event_bound"] else grouped).add(key)
        return grouped - exact

    def media_event(self, item):
        """A retained review may name an exact event without proving the current proxy source."""
        from .frigate_source import camera_source, origin
        from .security_events import safe_id

        event, camera = exact_event_id(item), item.get("camera")
        entries = self.hass.config_entries.async_entries("frigate")
        if not event or not safe_id(camera) or len(entries) != 1 or entries[0].disabled_by:
            return None
        fingerprint = origin(camera_source(self.hass, camera))
        if not fingerprint:
            return None
        if item.get("origin") is not None:
            return event if item["origin"] == fingerprint else None
        # Old exact single-source rows may remain useful, but conflicting retained
        # evidence must never be used to assign them to a new source.
        events = getattr(self._rt(), "security_events", None)
        if events is not None and (known := events.items.get(event)) is not None and (
                known.get("camera") != camera or known.get("origin") not in (None, fingerprint)):
            return None
        if any(i.get("event_bound") is True and i.get("event") == event and (
                i.get("camera") != camera or i.get("origin") not in (None, fingerprint))
               for i in self.items):
            return None
        return event

    def page_items(self, hours: float = 72) -> list[dict[str, Any]]:
        """Return the recorded words with a playback link only when the proxy can be bound."""
        return [{**i, "clip": clip_link(event, i["camera"], None) if (event := self.media_event(i)) else None}
                for i in self.recent(None, hours)[:30]]

    def summaries(self, hours: float = 24) -> dict[str, Any]:
        """What the summaries sensor shows: the newest summary per camera and the last ten, for dashboards and
        automations (in place of helpers an outside camera-AI automation used to fill). Never who it probably was:
        a dashboard is seen by guests too."""
        def shown(i: dict[str, Any]) -> dict[str, Any]:
            out = {k: i.get(k) for k in ("time", "local", "camera", "summary", "kind", "worth", "threat")}  # threat is None when nothing rated it
            if ev := self.media_event(i):
                out["thumbnail"] = f"/api/frigate/notifications/{ev}/thumbnail.jpg"
            return out

        recent = [shown(i) for i in self.recent(None, hours)]
        latest: dict[str, Any] = {}
        for i in recent:
            latest.setdefault(i["camera"], i)
        return {"latest": latest, "recent": recent[:10]}

    async def async_latest(self, camera: str) -> dict[str, Any]:
        """Watch the latest review from this camera now (check_now). With Frigate's summaries as the source, its
        summary is read (no AI here); a review Frigate hasn't summarised yet is said to be waiting, not looked at."""
        stamp = self._stamp()
        if self._stopped or not self.enabled or camera not in self.cameras():
            return {"skipped": "clip watch is not active for this camera"}
        url = frigate_url(self.hass)
        if not url:
            return {"error": "Frigate isn't set up in Home Assistant"}
        async with asyncio.timeout(15):
            resp = await async_get_clientsession(self.hass).get(f"{url}/api/review", params={"cameras": camera, "limit": "1"})
            reviews = await resp.json() if resp.status == 200 else []
        if stamp != self._stamp() or self._stopped:
            return {"skipped": "clip watch context changed"}
        if not reviews:
            return {"error": "no recent review from that camera"}
        if self._opt(CONF_CLIP_SOURCE, SOURCES) == "frigate":
            return await self.async_watch(reviews[0], frigate_summary=True, force=True)
        return await self.async_watch(reviews[0], force=True)
