"""Event clips: watching what happened, not just a single picture.

Frigate keeps a short clip of each event. With this on, Sentient fetches the clip for an event (straight
from Frigate, on the local network), saves it in Home Assistant's local media folder and hands it to the
same AI task as everything else — Home Assistant's Google AI already accepts video. The answer is a
sentence or two about what actually happened: "A man in a hi-vis jacket left a parcel by the door and went."

Used after a camera-security alert (the clip is watched once the event has finished, and the timeline
gets the fuller story), and for "what happened at the door?" / "what happened in the garden?" by voice.
One AI call per clip, counted on the meter. Off by default.
"""

from __future__ import annotations

import asyncio
from hashlib import sha256
import logging
import uuid
from pathlib import Path
from typing import Any, Callable

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .language import write_in_line
from .ai import async_generate, gate
from .numeric import finite_float
from .frigate_source import camera_source, origin
from .media import read_media
from .const import CONF_AI_TASK_ENTITY, CONF_CLIP_KEEP, CONF_EVENT_CLIPS, CONF_SMART_AI

_LOGGER = logging.getLogger(__name__)

MAX_BYTES = 25 * 1024 * 1024  # a 10–30 second clip is a few MB
SETTLE = 45  # seconds after an alert before the clip is asked for — Frigate finishes it when the event ends


class Clips:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self.last: dict[str, Any] = {}
        self._stopped = False
        self._generation = 0
        self._busy: set[str] = set()
        self._exact_clip_receipt: tuple | None = None

    async def async_start(self) -> None:
        self._stopped = False

    def async_stop(self) -> None:
        self._stopped = True
        self.invalidate()

    def invalidate(self) -> None:
        self._generation += 1
        self._exact_clip_receipt = None

    def _stamp(self) -> tuple:
        rt = self._rt()
        speech = getattr(rt, "speech", None)
        return (self._generation, id(self.options), getattr(speech, "_privacy_generation", 0),
                getattr(speech, "_guest_generation", 0), getattr(speech, "guest_mode", False),
                getattr(getattr(rt, "ai", None), "_generation", 0))

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_EVENT_CLIPS, False))

    def frigate_url(self, camera: str) -> str | None:
        binding = camera_source(self.hass, camera)
        return binding[1] if binding else None

    @staticmethod
    def camera_name(camera: str) -> str:
        """camera.front_door -> front_door (Frigate's own name for it)."""
        return camera.split(".", 1)[-1]

    async def async_latest_event(self, camera: str, since: float | None = None) -> dict[str, Any] | None:
        binding = camera_source(self.hass, camera)
        url = self.frigate_url(camera)
        if not url or not binding:
            return None
        params = {"cameras": binding[2], "limit": "1", "has_clip": "1", "include_thumbnails": "0"}
        if since:
            params["after"] = str(int(since))
        session = async_get_clientsession(self.hass)
        async with asyncio.timeout(15):
            resp = await session.get(f"{url}/api/events", params=params)
            if resp.status != 200:
                return None
            events = await resp.json()
        from .security_events import normal_event

        if camera_source(self.hass, camera) != binding or not isinstance(events, list) or not events:
            return None
        # Frigate may retain clips longer than Sentient retains its own event index.
        row = normal_event(events[0], retained_only=False)
        if (not row or row["camera"] != binding[2] or not row["has_clip"]
                or (since is not None and row["start"] < since)):
            return None
        return {**events[0], "camera": self.camera_name(camera)}

    async def async_save_clip(self, event_id: str, camera: str, span: tuple[float, float] | None = None,
                              name: str | None = None, *, fingerprint: list[str] | None = None) -> str | None:
        """Download the clip into local media; the media-source id for the AI task, or None."""
        from .security_events import safe_id

        binding = camera_source(self.hass, camera)
        url, local = self.frigate_url(camera), (self.hass.config.media_dirs or {}).get("local")
        if not safe_id(event_id):
            return None
        if not url or not local:
            return None
        session = async_get_clientsession(self.hass)
        async with asyncio.timeout(60):
            async with session.get(f"{url}/api/events/{event_id}/clip.mp4") as resp:
                if resp.status != 200:
                    return None
                data = await read_media(resp, MAX_BYTES)
            native_h264 = bool(fingerprint is not None and data and b"avc1" in data[:400_000] and b"hev1" not in data[:400_000]
                               and b"hvc1" not in data[:400_000])
            if data and (b"hev1" in data[:400_000] or b"hvc1" in data[:400_000]) and span:
                # H.265, which the AI can't read: Frigate's own small H.264 preview of the same moments instead
                async with session.get(f"{url}/api/{binding[2] if binding else self.camera_name(camera)}/start/{int(span[0])}/end/{int(span[1]) + 1}/preview.mp4") as resp:
                    data = await read_media(resp, MAX_BYTES) if resp.status == 200 else None
        if not data or len(data) > MAX_BYTES or camera_source(self.hass, camera) != binding:
            return None
        name = name or f"clip_{self.camera_name(camera)}_{uuid.uuid4().hex}.mp4"

        def write() -> None:
            folder = Path(local) / "sentient"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
            if fingerprint is not None and native_h264:
                fingerprint.append(sha256(data).hexdigest())

        await self.hass.async_add_executor_job(write)
        return f"media-source://media_source/local/sentient/{name}"

    async def async_what_happened(self, camera: str, question: str | None = None, since: float | None = None,
                                  force: bool = False, event_id: str | None = None, *,
                                  permitted: Callable[[], bool] | None = None) -> dict[str, Any]:
        """Watch the latest event, unless a valid cached clip summary answers already."""
        stamp = self._stamp()
        rt = self._rt()
        binding = camera_source(self.hass, camera)

        def current() -> bool:
            return (not self._stopped and stamp == self._stamp() and (force or self.enabled)
                    and camera_source(self.hass, camera) == binding and (permitted is None or permitted()))

        if self._stopped:
            return {"skipped": "event clip review stopped"}
        if permitted is not None and not permitted():
            return {"skipped": "event clip access changed"}
        entries = self.hass.config_entries.async_entries("frigate")
        if entries and binding is None:
            return {"error": "the camera's Frigate source could not be verified"}
        if len(entries) <= 1 and rt is not None and since is None and event_id is None and not question and (cw := getattr(rt, "clipwatch", None)) is not None and cw.enabled \
                and self.camera_name(camera) in cw.cameras() and (seen := [row for row in cw.recent(self.camera_name(camera), 12)
                                    if not entries or row.get("origin") == origin(binding)]):
            from .clipwatch import exact_event_id

            return {"already_watched": [{"when": i["local"], "what": i["summary"], "event_id": exact_event_id(i), **({"probably": i["whose"]} if exact_event_id(i) and i.get("whose") else {})}
                                        for i in seen[:8]],
                    "note": "Clips from this camera in the last 12 hours, newest first. Say only what's asked."}
        if not current():
            return {"skipped": "event clips are off in Sentient's settings"}
        key = self.camera_name(camera)
        if key in self._busy:
            return {"skipped": "clip review already running for this camera"}
        self._busy.add(key)
        try:
            return await self._analyse(camera, question, since, force, current, event_id)
        finally:
            self._busy.discard(key)

    async def _analyse(self, camera: str, question: str | None, since: float | None, force: bool,
                       current: Callable[[], bool], event_id: str | None = None) -> dict[str, Any]:
        rt = self._rt()
        try:
            if event_id is not None:
                row = await rt.security_events.async_event(camera, event_id) if getattr(rt, "security_events", None) is not None else None
                event = {"id": row["id"], "camera": row["camera"], "label": row["label"],
                         "start_time": row["start"], "end_time": row["end"], "has_snapshot": row["has_snapshot"],
                         "has_clip": row["has_clip"], "zones": row["zones"]} if row else None
            else:
                event = await self.async_latest_event(camera, since)
        except Exception as err:  # noqa: BLE001
            return {"error": f"couldn't reach Frigate: {err}"}
        if not current():
            return {"skipped": "event clip context changed"}
        if not isinstance(event, dict) or not event.get("id"):
            return {"error": "no recent clip from that camera"}
        if event.get("camera") and event["camera"] != self.camera_name(camera):
            return {"error": "the event does not belong to that camera"}
        start = finite_float(event.get("start_time"))
        end = finite_float(event.get("end_time")) if event.get("end_time") else (start + 20 if start is not None else None)
        if start is None or end is None or start <= 0 or end < start:
            return {"error": "invalid clip times"}
        try:
            when = dt_util.as_local(dt_util.utc_from_timestamp(start))
            dt_util.utc_from_timestamp(end)
        except (ValueError, OverflowError, OSError):
            return {"error": "invalid clip times"}
        shared = getattr(rt, "clip_analysis", None)
        provider = self.options.get(CONF_SMART_AI) or self.options.get(CONF_AI_TASK_ENTITY)
        from .clip_analysis import language_profile

        # An agent sometimes puts the generic "what happened?" wording into
        # question instead of leaving it blank. That alone doesn't warrant a
        # second paid look at the same finished, fully covered recording.
        # Never substitute a neutral summary for a specific question, a partial
        # clip, an unverified source or a different language/provider.
        if (shared is not None and shared.enabled and isinstance(question, str)
                and question.strip().casefold() in {"what happened", "what happened?"}
                and event.get("has_clip") is True and event.get("end_time")
                and event.get("camera") == self.camera_name(camera) and start < end <= dt_util.utcnow().timestamp()):
            from .clipwatch import MAX_SECONDS

            source = camera_source(self.hass, camera)
            language = language_profile(self.hass, self.options)
            if (len(self.hass.config_entries.async_entries("frigate")) == 1
                    and end - start <= MAX_SECONDS and language[0] == language[1]):
                saved = shared.reuse(camera, event["id"], start, end, provider, source=source, language=language)
                if saved and current():
                    return {"what_happened": saved["summary"], "when": when.strftime("%H:%M"),
                            "label": event.get("label"), "event_id": event["id"], "coverage_seconds": end - start,
                            "source": "saved matching clip analysis"}
        if len(self.hass.config_entries.async_entries("frigate")) <= 1 and shared is not None and shared.enabled and not question and event.get("end_time") and event.get("camera") == self.camera_name(camera):
            # Both paths use the same neutral schema and the same bounded event footage.
            from .clipwatch import MAX_SECONDS

            limited = False

            async def produce():
                nonlocal limited
                if not current():
                    return None
                if not rt.watches.spend("clips", force=force):
                    limited = True
                    return None
                return await rt.clipwatch._ask_ai(self.camera_name(camera), start, min(end, start + MAX_SECONDS),
                                                 event["id"], current, identity=False, provider=provider)

            try:
                result = await shared.analyse(camera, event["id"], start, min(end, start + MAX_SECONDS),
                                              provider, "neutral", produce, source=camera_source(self.hass, camera),
                                              language=language_profile(self.hass, self.options))
            except Exception as err:  # noqa: BLE001
                return {"error": str(err)}
            if not current():
                return {"skipped": "event clip context changed"}
            if limited:
                return {"skipped": "daily AI limit reached"}
            if not result:
                return {"error": "no clip description returned"}
            answer = result["summary"]
            self.last = {"camera": camera, "event": event["id"], "answer": answer, "time": when.isoformat()}
            self._ingest(rt, camera, event)
            rt.security_events.analysis(event["id"], camera, result)
            if getattr(rt, "incidents", None) is not None:
                rt.incidents.add(camera if camera.startswith("camera.") else f"camera.{camera}", answer,
                                 "clip", evidence="inferred", when=when, event_id=event["id"])
            return {"what_happened": answer, "when": when.strftime("%H:%M"), "label": event.get("label"),
                    "event_id": event["id"], "coverage_seconds": min(end - start, MAX_SECONDS)}
        from .selftest import ACTIVE
        from .clipwatch import MAX_SECONDS

        # Without an earlier structured analysis, an explicit generic question
        # keeps its ordinary prompt. Reuse only the very same original media
        # and exact provider request, not a claim about similar-looking clips.
        def prompt():
            return (question or "Watch this short home security clip.") + (
                " In one or two short spoken sentences, say what the person, animal or vehicle actually did — "
                "e.g. 'A delivery driver left a parcel by the door and went.' Describe only what's visible; no "
                "guesses at names, no camera names, IDs or times.") + write_in_line(self.hass, self.options, spoken=True)

        instructions = prompt()
        language = language_profile(self.hass, self.options)
        source = camera_source(self.hass, camera)
        owner = gate(self.hass)

        def receipt_key():
            if (ACTIVE.get() or shared is None or not shared.enabled or not current() or not source
                    or not provider or owner is None or owner is not gate(self.hass)
                    or owner.fails_in_row or getattr(rt.speech, "guest_mode", False)
                    or not (state := self.hass.states.get(provider)) or state.state in ("unknown", "unavailable")
                    or not isinstance(question, str) or question.strip().casefold() not in {"what happened", "what happened?"}
                    or len(self.hass.config_entries.async_entries("frigate")) != 1
                    or event.get("has_clip") is not True or not event.get("end_time")
                    or event.get("camera") != self.camera_name(camera)
                    or not (start < end <= dt_util.utcnow().timestamp() and end - start <= MAX_SECONDS)):
                return None
            if (language_profile(self.hass, self.options) != language or camera_source(self.hass, camera) != source
                    or provider != (self.options.get(CONF_SMART_AI) or self.options.get(CONF_AI_TASK_ENTITY))):
                return None
            from .security_events import CONF_EVENT_EVIDENCE

            events = getattr(rt, "security_events", None)
            row = events.items.get(event["id"]) if events is not None and events.on(CONF_EVENT_EVIDENCE) else None
            zones = event.get("entered_zones") or event.get("zones") or []
            if not isinstance(zones, list) or not all(isinstance(zone, str) for zone in zones):
                return None
            if (not row or row.get("origin") != origin(source) or row.get("camera") != self.camera_name(camera)
                    or row.get("start") != start or row.get("end") != end or row.get("label") != event.get("label")
                    or row.get("has_clip") is not True or sorted(row.get("zones") or []) != sorted(zones)):
                return None
            if not events.in_scope(row):
                return None
            return (self._stamp(), source, camera, event["id"], start, end, event.get("label"),
                    tuple(sorted(row.get("zones") or [])), provider, language, instructions)

        key = receipt_key()
        cached = self._exact_clip_receipt
        if cached is not None and (key != cached[0] or not 0 <= (dt_util.utcnow() - cached[1]).total_seconds() < 3600):
            self._exact_clip_receipt = cached = None
        # Only defer budget debit for a compatible candidate. Missing/changed
        # footage still follows the usual cost limit before inference.
        if cached is None and rt is not None and not rt.watches.spend("clips", force=force):
            return {"skipped": "daily AI limit reached"}
        name = f"clip_{self.camera_name(camera)}_{uuid.uuid4().hex}.mp4"
        keep = bool(self.options.get(CONF_CLIP_KEEP))
        fingerprint: list[str] = []
        matched = False
        before = None
        try:
            media = await self.async_save_clip(event["id"], camera, (start, end), name=name,
                                               **({"fingerprint": fingerprint} if key is not None else {}))
            if not current():
                return {"skipped": "event clip context changed"}
            if media is None:
                return {"error": "the clip isn't available"}
            if (cached is not None and fingerprint == [cached[2]] and key == receipt_key()
                    and self._exact_clip_receipt is cached):
                matched = True
                shared.hits += 1
                response = {"data": cached[3]}
            else:
                if cached is not None and rt is not None and not rt.watches.spend("clips", force=force):
                    return {"skipped": "daily AI limit reached"}
                data: dict[str, Any] = {
                    "task_name": "Sentient: what happened", "instructions": prompt(),
                    "attachments": [{"media_content_id": media, "media_content_type": "video/mp4"}],
                }
                if ai := self.options.get(CONF_SMART_AI) or self.options.get(CONF_AI_TASK_ENTITY):
                    data["entity_id"] = ai
                if key is not None and key == receipt_key() and fingerprint:
                    before = (owner.day, owner.service_attempts, owner.backup_today, owner._generation)
                response = await async_generate(self.hass, data)
        except Exception as err:  # noqa: BLE001
            return {"error": str(err)}
        finally:
            if (not (keep and self.options.get(CONF_CLIP_KEEP)) or not current()) and (local := (self.hass.config.media_dirs or {}).get("local")):
                await self.hass.async_add_executor_job(lambda: (Path(local) / "sentient" / name).unlink(missing_ok=True))
        if not current():
            return {"skipped": "event clip context changed"}
        answer = response.get("data") if isinstance(response, dict) else None
        if not isinstance(answer, str) or not answer.strip():
            return {"error": "no clip description returned"}
        answer = answer.strip()
        if (before is not None and len(answer) <= 1200 and key == receipt_key()
                and before == (owner.day, owner.service_attempts - 1, owner.backup_today, owner._generation)):
            self._exact_clip_receipt = (key, dt_util.utcnow(), fingerprint[0], answer)
        if matched:
            if key != receipt_key() or self._exact_clip_receipt is not cached:
                return {"skipped": "event clip context changed"}
            return {"what_happened": answer, "when": when.strftime("%H:%M"), "label": event.get("label"),
                    "event_id": event["id"], "source": "saved matching clip analysis"}
        self.last = {"camera": camera, "event": event["id"], "answer": answer, "time": when.isoformat()}
        if rt is not None and getattr(rt, "incidents", None) is not None:
            rt.incidents.add(camera if camera.startswith("camera.") else f"camera.{camera}", answer,
                             "clip", evidence="inferred", when=when, event_id=event["id"])
        if getattr(rt, "security_events", None) is not None:
            self._ingest(rt, camera, event)
            if not question:
                rt.security_events.analysis(event["id"], camera, {"summary": answer})
        return {"what_happened": answer, "when": when.strftime("%H:%M"), "label": event.get("label"), "event_id": event["id"]}

    def _ingest(self, rt, camera, event):
        binding = camera_source(self.hass, camera)
        if binding:
            config = self.hass.config_entries.async_get_entry(binding[0])
            rt.security_events.ingest({**event, "camera": binding[2]}, config)
        else:
            rt.security_events.ingest(event)

    async def async_after_alert(self, camera: str, text: str, stamp: tuple | None = None,
                               event_id: str | None = None) -> None:
        """Once the event's over, watch the clip and add the fuller story to the timeline."""
        stamp = self._stamp() if stamp is None else stamp
        if self._stopped or not self.enabled or stamp != self._stamp():
            return
        started = dt_util.utcnow().timestamp() - 120
        await asyncio.sleep(SETTLE)
        if self._stopped or not self.enabled or stamp != self._stamp():
            return
        rt = self._rt()
        reuse = getattr(getattr(rt, "clipwatch", None), "post_alert_summary", None)
        if event_id is not None and callable(reuse):
            try:
                summary = reuse(camera, event_id, started)
            except Exception:  # noqa: BLE001 - uncertain reuse must not break the ordinary clip review
                _LOGGER.debug("Couldn't establish the saved review's exact scope", exc_info=True)
                summary = None
            if summary:
                if stamp == self._stamp() and not self._stopped and self.enabled:
                    # Frigate's earlier inference is not a newly watched clip.
                    # A second alert about the same event needn't duplicate this
                    # enrichment row; its own initial alert remains untouched.
                    if not any(item.get("source") == "frigate_review_reuse" and item.get("event_id") == event_id
                               and item.get("camera") == self.camera_name(camera) for item in rt.timeline.items):
                        rt.timeline.add("security", f"Frigate review: {summary}",
                                        f"Saved review for the matched event, not a new clip look · after: {text[:80]}",
                                        source="frigate_review_reuse", event_id=event_id, camera=self.camera_name(camera),
                                        event_link="camera/time candidate")
                return
        if event_id is not None:
            out = await self.async_what_happened(camera, since=started, event_id=event_id)
        else:
            out = await self.async_what_happened(camera, since=started)
        if (not self._stopped and self.enabled and stamp == self._stamp()
                and (rt := self._rt()) is not None and out.get("what_happened")):
            rt.timeline.add("security", f"Clip: {out['what_happened']}", f"after: {text[:80]}")
