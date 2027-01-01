"""The drive: which cars are parked there, kept up to date cheaply.

Uses a camera spot (named "drive" by default — any spot drawn on the Spots tab will do). When the
camera's motion or car sensors settle down after activity, Sentient takes one AI look at just that
spot: how many cars, and a few words on each. Arrivals and departures go on the timeline, the
answer goes to every voice ("is my car on the drive?") and a sensor shows it.

Cheap: one look per burst of activity at most, never more than once every few minutes, and only
when the drive actually looks different from last time (a quick picture comparison, no AI). Looks
count towards the daily AI limit. Nothing set up (no spot): it does nothing.
"""

from __future__ import annotations

from datetime import timedelta
import logging
import re
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .ai import async_generate
from .const import (
    CONF_AI_TASK_ENTITY,
    CONF_DRIVE_CAMERA,
    CONF_DRIVE_SPOT,
    CONF_DRIVE_TRIGGERS,
    CONF_KNOWN_CARS,
    DEFAULT_DRIVE_SPOT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

EVENT_DRIVE = f"{DOMAIN}_drive"
SETTLE_SECONDS = 25  # after the last movement: the car's parked, the doors are shut
COOLDOWN = timedelta(minutes=3)
CHANGED = 0.06  # share of the drive picture that must look different before the AI is asked
MAX_COOLDOWN = timedelta(hours=1)  # cars passing on the road: each look that finds nothing new waits twice as long
_TRIGGER_WORDS = ("motion", "car", "vehicle", "occupancy", "all_occupancy")
OWNER_QUESTION = re.compile(
    r"whose (?:cars?|vehicles?|vans?) (?:is|are) (?:(?:currently|parked) )?"
    r"(?:on|in) (?:the|my|our) drive(?:way)?(?: (?:right )?now)?[?.!]*", re.I)
_GENERIC = {"a", "an", "the", "car", "vehicle", "dark", "light", "small", "large", "big", "only", "one"}
_COLOURS = {"black", "blue", "brown", "gold", "green", "grey", "orange", "pink", "purple", "red", "silver", "white", "yellow"}
_UNCERTAIN = re.compile(r"\b(?:and|or|possibly|maybe|probably|appears|looks like|not|unclear|unknown)\b", re.I)
VEHICLE_MATCH = "The visible details match the saved vehicle."
VEHICLE_NOT_VERIFIED = "I couldn't verify a match for that vehicle in the drawn area."
NO_VEHICLES = "I can't see any vehicles in the drawn area."
VEHICLE_CLARIFY = "Which vehicle do you mean? Please ask again with its colour and type."


def vehicle_task():
    """Describe vehicles independently of any saved names or descriptions."""
    return {
        "instructions": (
            "Look only inside the drawn area of this camera image. Everything outside it is blacked out. "
            "Count the cars, vans and trucks parked inside the outline, ignoring vehicles beyond it. "
            "Give one comma-separated description per parked vehicle using clearly visible colour and body type. "
            "Include a make or model only if clearly identifiable. Count a partly visible vehicle only if you can "
            "recognise the vehicle and tell its colour. Use English vehicle descriptions for local matching. "
            "Never infer an owner. Set unsure if the area is unreadable, obstructed or not shown, including a "
            "dark, frozen, offline or interior view. A count of zero requires a clear view of the drawn area."
        ),
        "structure": {
            "cars": {"description": "Number of vehicles parked inside the drawn area", "required": True,
                     "selector": {"number": {"min": 0, "max": 10}}},
            "description": {"description": "Visible details per vehicle, comma-separated; empty if none",
                            "required": False, "selector": {"text": {}}},
            "unsure": {"description": "The drawn area cannot be reliably assessed", "required": False,
                       "selector": {"boolean": {}}},
        },
    }


def vehicle_observation(data) -> tuple[int, str] | None:
    """Return only a usable count with optional independently visible details."""
    from .numeric import finite_float

    if not isinstance(data, dict) or data.get("unsure") not in (None, False, "false", "no"):
        return None
    count = data.get("cars")
    if isinstance(count, bool) or (number := finite_float(count)) is None or not 0 <= number <= 10 or not number.is_integer():
        return None
    description = data.get("description")
    details = " ".join(description.split()).strip(" .") if isinstance(description, str) else ""
    return (int(number), details) if number or not details else None


async def async_owner_answer(hass, rt, context, device_id, *, private=False) -> str:
    from .llm_api import _entity_read_permission, _exposed
    from .voice_id import private_history

    unavailable = "I can't verify whose vehicles are on the drive."
    drive = getattr(rt, "drive", None)
    if private or private_history(rt, device_id) or drive is None or not (spot := drive.spot()):
        return unavailable
    camera = spot["camera"]
    readable = await _entity_read_permission(hass, context)
    if private_history(rt, device_id) or drive.spot() != spot or not readable(camera) or not _exposed(hass, camera):
        return unavailable
    return drive.owner_answer()


def _vehicle_words(description: str) -> set[str]:
    words = description.casefold().replace("station wagon", "estate")
    return {{"gray": "grey", "wagon": "estate"}.get(word, word)
            for word in re.findall(r"\w+", words) if word not in _GENERIC}


def _source(spot: dict[str, Any] | None) -> dict[str, Any] | None:
    return {key: spot.get(key) for key in ("camera", "box", "points")} if spot else None


def _per_vehicle(cars: int | None, description: str, known: list[tuple[str, str]]) -> list[tuple[str, str | None]]:
    """[(what was seen, the one saved owner it matches or None)] when each parked vehicle has its own description."""
    observations = [part.strip() for part in description.split(",") if part.strip()]
    if not cars or len(observations) != cars:
        return []
    candidates = [(owner, _vehicle_words(details)) for owner, details in known]
    pairs: list[tuple[str, str | None]] = []
    for observation in observations:
        owner = None
        if not _UNCERTAIN.search(observation):
            visible = _vehicle_words(observation)
            owners = {who for who, needed in candidates
                      if len(needed) >= 2 and needed <= visible
                      and (not needed & _COLOURS or needed & _COLOURS == visible & _COLOURS)}
            if len(owners) == 1:
                owner = owners.pop()
        pairs.append((observation, owner))
    return pairs


def _owners(cars: int | None, description: str, known: list[tuple[str, str]]) -> list[str]:
    """Name only a unique match supported by one parked vehicle's visible details."""
    matches = [owner for _, owner in _per_vehicle(cars, description, known) if owner]
    return [owner for owner in matches if matches.count(owner) == 1]


def _unmatched(cars: int | None, description: str, known: list[tuple[str, str]]) -> list[str]:
    """What was seen on the drive that couldn't be tied to exactly one saved car."""
    pairs = _per_vehicle(cars, description, known)
    matches = [owner for _, owner in pairs if owner]
    return [seen for seen, owner in pairs if owner is None or matches.count(owner) > 1]


def known_cars(options: dict[str, Any]) -> list[tuple[str, str]]:
    """[(whose, what it looks like)] from the settings: one 'Sam: dark grey hatchback' per line."""
    out = []
    for line in str(options.get(CONF_KNOWN_CARS) or "").splitlines():
        who, _, what = line.partition(":")
        if who.strip() and what.strip():
            out.append((who.strip(), what.strip()))
    return out


def saved_driver(options, owner: str) -> str | None:
    """Require one exact name with enough distinguishing words; never repair a name by similarity."""
    from .voice_locale import clean

    matches = [(name, details) for name, details in known_cars(options) if clean(name) == owner]
    if len(matches) == 1 and len(_vehicle_words(matches[0][1])) >= 2:
        return matches[0][0]
    return None


def vehicle_answer(cars: int, description: str, owner: str, known: list[tuple[str, str]]) -> str:
    if not cars:
        return NO_VEHICLES
    if owner in _owners(cars, description, known):
        # A less specific saved description cannot identify a vehicle when another saved entry
        # includes all the same details and would require additional distinguishing evidence.
        needed = next(_vehicle_words(details) for name, details in known if name == owner)
        if not any(needed <= _vehicle_words(details) for name, details in known if name != owner):
            return VEHICLE_MATCH
    return VEHICLE_NOT_VERIFIED


_CAR_WORDS = re.compile(r"\b(?:cars?|vans?|vehicles?|lorry|truck|trailer|drive(?:way)?|parked)\b", re.I)
_VEHICLE = r"(?:cars?|vans?|trucks?|lorr(?:y|ies)|vehicles?)"
_OWNER_WORDS = re.compile(
    rf"\b(?:who owns|owner of)\b[^?]*\b{_VEHICLE}\b|"
    rf"\b{_VEHICLE}\b[^?]*\b(?:belongs? to|owned by)\b|"
    rf"\bwhose (?:[\w-]+ ){{0,2}}{_VEHICLE}\b|"
    r"^(?:please )?(?:is|are|does|do you see|can you see|describe (?:if|whether)|check (?:if|whether)) "
    rf"(?:still )?(?:[\w-]+['’]s|my|your|our|his|her|their) (?:[\w-]+ ){{0,2}}{_VEHICLE}\b",
    re.I,
)


def asks_for_vehicle_owner(text: str) -> bool:
    return bool(_OWNER_WORDS.search(text.strip()))


def cars_context(options: dict[str, Any], question: str) -> str:
    """The saved cars, for a camera question that names someone or asks about cars, else nothing.

    Only the cars of people the question names (or all of them for 'whose car…'), so a question about
    something else never sends them. The drive's own look is separate: it never sees names (see Drive).
    """
    known = known_cars(options)
    asked = question or ""
    if not known:
        return ""
    named = [(who, what) for who, what in known
             if re.search(rf"\b{re.escape(who)}\b", asked, re.I)]
    chosen = named or (known if _CAR_WORDS.search(asked) else [])
    if not chosen:
        return ""
    return (" The household's saved cars, to tell whose is whose: "
            + "; ".join(f"{who}: {what}" for who, what in chosen)
            + ". Judge by colour and body type. If a vehicle doesn't clearly match, say you can't tell rather than guessing.")


class Drive:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.drive")
        self.state: dict[str, Any] = {}  # cars, description, checked
        self._unsub = None
        self._pending = None
        self._last_look = None
        self._last_source = None
        self._last_scope = None
        self._vehicle_record = None  # last clear, source-bound observation produced by this runtime
        self._same = 0  # looks in a row that found nothing new
        self.skipped = 0  # looks saved because the picture hadn't changed
        self._triggers: set[str] = set()
        self._occupancy_triggers: set[str] = set()
        self._occupancy_changed = False

    async def async_start(self) -> None:
        self.state = (await self._store.async_load() or {}).get("state", {})
        self.async_setup_triggers()

    @callback
    def async_setup_triggers(self) -> None:
        self.async_stop()
        if self.spot() is None:
            return
        self._triggers = set(self.triggers())
        if not self._triggers:
            return
        registry = er.async_get(self.hass)
        self._occupancy_triggers = {
            entity_id for entity_id in self._triggers
            if (entry := registry.async_get(entity_id)) is not None and entry.platform == "frigate"
            and (entry.unique_id.split(":", 2)[1:2] == ["occupancy_sensor"] or entity_id.endswith("_occupancy"))
        }

        @callback
        def _wanted(data) -> bool:
            return data["entity_id"] in self._triggers

        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed, event_filter=_wanted)

    @callback
    def async_stop(self) -> None:
        self._occupancy_changed = False
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._pending:
            self._pending()
            self._pending = None

    # ----- set-up -----------------------------------------------------------------------
    def spot(self) -> dict[str, Any] | None:
        rt = self._rt()
        if rt is None:
            return None
        name = self.options.get(CONF_DRIVE_SPOT) or DEFAULT_DRIVE_SPOT
        key = rt.spots.find_any(name)
        spot = rt.spots.spots.get(key or "")
        if spot is None:
            return None
        camera = self.options.get(CONF_DRIVE_CAMERA)
        return spot if not camera or spot["camera"] == camera else None

    def triggers(self) -> list[str]:
        """The sensors chosen, or the camera's own motion/car sensors."""
        if chosen := self.options.get(CONF_DRIVE_TRIGGERS):
            return list(chosen)
        spot = self.spot()
        if spot is None:
            return []
        reg = er.async_get(self.hass)
        cam = reg.async_get(spot["camera"])
        if cam is None or not cam.device_id:
            return []
        return [
            e.entity_id for e in er.async_entries_for_device(reg, cam.device_id)
            if e.domain == "binary_sensor" and not e.disabled_by
            and any(w in e.entity_id for w in _TRIGGER_WORDS) and "person" not in e.entity_id
            and "cat" not in e.entity_id and "dog" not in e.entity_id and "bicycle" not in e.entity_id
        ]

    # ----- watching ---------------------------------------------------------------------
    def _moving(self) -> bool:
        return any((state := self.hass.states.get(entity_id)) is not None and state.state == STATE_ON
                   for entity_id in self._triggers - self._occupancy_triggers)

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or old.state == new.state:
            return  # new entities, reconnections and attribute edits aren't driveway changes
        if old.state not in (STATE_OFF, STATE_ON) or new.state not in (STATE_OFF, STATE_ON):
            return
        if self._pending:
            self._pending()
            self._pending = None
        if new.entity_id in self._occupancy_triggers:
            # A stationary car keeps occupancy on. A real occupancy edge is
            # useful, but only movement should stop the camera looking.
            self._occupancy_changed = True
            self._same = 0
        if self._moving():
            return

        @callback
        def _go(now) -> None:
            self._pending = None
            if self._moving():
                return
            if (self._occupancy_changed and self._last_look and (spot := self.spot())
                    and self._last_source == _source(spot) and self._last_scope == self._scope(spot["camera"])):
                remaining = (self.cooldown() - (dt_util.as_utc(now) - self._last_look)).total_seconds()
                if remaining > 0:
                    self._pending = async_call_later(self.hass, remaining, _go)
                    return
            self._occupancy_changed = False
            self.hass.async_create_task(self.async_check(), eager_start=False)

        self._pending = async_call_later(self.hass, SETTLE_SECONDS, _go)

    def _binding(self, camera: str) -> tuple[str | None, str | None]:
        from .frigate_source import camera_source, origin

        entry = er.async_get(self.hass).async_get(camera)
        return entry.id if entry is not None else None, origin(camera_source(self.hass, camera))

    def _scope(self, camera: str) -> tuple:
        from .request_evidence import privacy_stamp

        return self._binding(camera), privacy_stamp(self._rt())

    async def async_check(self, force: bool = False) -> dict[str, Any]:
        from .request_evidence import CROP_FAILED, CROP_FRESH, CROP_NO_ANSWER, log_drive, privacy_stamp

        rt = self._rt()
        stamp = privacy_stamp(rt)

        def record(sentence):
            if force and self._rt() is rt:  # ordinary automatic updates are already logged when something changes
                log_drive(rt, sentence, stamp)

        spot = self.spot()
        if rt is None or spot is None:
            record(CROP_FAILED)
            return {"error": "No drive spot: draw one called 'drive' on the camera that can see it"}
        source = _source(spot)
        camera = spot["camera"]
        scope = self._scope(camera)
        options = self.options
        same_source = source == self.state.get("source") and list(scope[0]) == self.state.get("source_binding")

        def current():
            state = self.hass.states.get(camera)
            return (self._rt() is rt and self.options is options and self._scope(camera) == scope
                    and _source(self.spot()) == source and state is not None and state.state != STATE_UNAVAILABLE)

        def invalidated(*, prepared=False):
            record(CROP_NO_ANSWER if prepared else CROP_FAILED)
            return {"error": "Driveway check changed while running", "checked_now": False, "cars": None}

        now = dt_util.utcnow()
        if not current():
            return invalidated()
        if (not force and source == self._last_source and scope == self._last_scope
                and self._last_look and now - self._last_look < self.cooldown()):
            return self.describe()
        from .spots import SpotUnavailable, _key

        # Older saved fingerprints could describe a different capture from the AI result.
        previous = (self.state.get("fingerprint") if not force and same_source
                    and self.state.get("fingerprint_same_frame") is True
                    and not self.state.get("unclear") else None)
        try:
            attachment, fingerprint = await rt.spots.async_cropped_observation(
                camera, _key(spot["name"]), previous=previous, threshold=CHANGED)
        except SpotUnavailable as err:
            record(CROP_FAILED)
            # never the whole frame instead, and never "empty": the drive simply wasn't checked this time
            return {**self.describe(), "error": str(err), "checked_now": False}
        if not current():
            return invalidated(prepared=attachment is not None)
        if attachment is None:
            self.skipped += 1
            return self.describe()  # the exact observed frame is unchanged: no AI call or image file
        self._last_look = now
        self._last_source = source
        self._last_scope = scope

        data: dict[str, Any] = {
            "task_name": "Sentient: the drive",
            "instructions": (
                "This picture shows only the drive of a house. Count the cars or vans parked on it (ignore "
                "anything on the road beyond). Give one comma-separated description per parked vehicle, "
                "including visible colour, body type and a make or model only if clearly identifiable. "
                "Everything outside the drive is blacked out: count a vehicle that is only partly visible only "
                "if enough of it shows to recognise it as a vehicle and tell its colour. "
                "Describe visual details only; do not infer an owner. If it's too dark or unclear to tell — "
                "or the picture is black, grey, frozen, "
                "a 'camera asleep/offline' screen or otherwise doesn't clearly show the drive — set unsure rather than "
                "saying it's empty."
            ),
            "structure": {
                "cars": {"description": "How many cars or vans are on the drive", "required": True,
                         "selector": {"number": {"min": 0, "max": 10}}},
                "description": {"description": "A few words on each, comma-separated; empty if none", "required": False,
                                "selector": {"text": {}}},
                "unsure": {"description": "Too dark, unclear, or not a real live view of the drive", "required": False,
                           "selector": {"boolean": {}}},
            },
            "attachments": [attachment],
        }
        if ai_entity := self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai_entity
        if not rt.watches.spend("drive", force=force):
            return self.describe()
        try:
            response = await async_generate(self.hass, data)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Drive look failed: %s", err)
            record(CROP_NO_ANSWER)
            return {"error": str(err)}
        result = response.get("data") if isinstance(response, dict) else None
        if not current():
            return invalidated(prepared=True)
        observed = vehicle_observation(result)
        unsure = observed is None
        cars, description = observed if observed is not None else (None, "")
        recorded_change = False
        before = self.state.get("cars") if same_source else None
        if unsure:
            self.state["unclear"] = True
        else:
            known = self.known()
            had = set(_owners(before, self.state.get("description") or "", known))
            whose = set(_owners(cars, description, known))
            self._same = self._same + 1 if cars == before else 0
            self.state = {"cars": cars, "description": description, "checked": now.isoformat(), "source": source,
                          "source_binding": list(scope[0]),
                          "changed": now.isoformat() if cars != before else self.state.get("changed")}
            self._vehicle_record = (self.state, scope)
            if before is not None and cars != before:
                if cars > before:
                    came = whose - had if cars == before + 1 and len(had) == before and had <= whose else set()
                    name = f"{came.pop()}'s car" if len(came) == 1 else "A car"
                    text = f"{name} arrived on the drive" + (f" — now {description}" if description else "")
                else:
                    gone = had - whose if before == cars + 1 and len(whose) == cars and whose <= had else set()
                    name = f"{gone.pop()}'s car" if len(gone) == 1 else "A car"
                    text = f"{name} left the drive" + (
                        f" — {description} still there" if cars and description else " — it's clear now" if not cars else "")
                proof = (CROP_FRESH if self._rt() is rt and privacy_stamp(rt) == stamp
                         and not rt.speech.guest_mode else None)
                rt.timeline.add("drive", text, f"{cars} on the drive", evidence_detail=proof)
                recorded_change = True
        if not recorded_change:
            record(CROP_NO_ANSWER if unsure else CROP_FRESH)
        if fingerprint and not unsure:
            self.state["fingerprint"] = fingerprint
            self.state["fingerprint_same_frame"] = True
        self._store.async_delay_save(lambda: {"state": self.state}, 2)
        self.hass.bus.async_fire(EVENT_DRIVE, self.describe())
        return self.describe()

    def known(self) -> list[tuple[str, str]]:
        """[(whose, what it looks like)] from the settings: one 'Sam: dark grey hatchback' per line."""
        return known_cars(self.options)

    def recent_vehicle_record(self):
        """Reuse only a recent clear observation for the current outline, between activity checks."""
        from .camera_reply import fresh_since

        row = self.state
        spot = self.spot()
        if self._vehicle_record is None or self._vehicle_record[0] is not row or spot is None:
            return None
        scope = self._scope(spot["camera"])
        checked = dt_util.parse_datetime(row.get("checked") or "")
        if (checked is not None and checked == self._last_look and fresh_since(checked)
                and scope == self._vehicle_record[1] and row.get("source") == _source(spot)
                and not row.get("unclear") and not self._pending and not self._moving()):
            return row

    def cooldown(self) -> timedelta:
        return min(MAX_COOLDOWN, COOLDOWN * (2 ** min(self._same, 6)))

    def describe(self) -> dict[str, Any]:
        if not self.state:
            return {"cars": None}
        checked = dt_util.parse_datetime(self.state.get("checked") or "")
        spot = self.spot()
        binding = self.state.get("source_binding")
        unclear = (bool(self.state.get("unclear")) or self.state.get("source") != _source(spot)
                   or (binding is not None and (spot is None or list(self._binding(spot["camera"])) != binding)))
        return {
            "cars": self.state.get("cars"),
            "description": self.state.get("description") or "",
            "checked": dt_util.as_local(checked).strftime("%H:%M") if checked else None,
            "checked_at": self.state.get("checked"),
            "changed_at": self.state.get("changed"),
            "whose": [] if unclear else _owners(self.state.get("cars"), self.state.get("description") or "", self.known()),
            "unclear": unclear,
        }

    def owner_answer(self) -> str:
        """Answer from the latest clear observation and say how old it is."""
        from .watches import local_when

        result = self.describe()
        checked = dt_util.parse_datetime(result.get("checked_at") or "")
        if result.get("unclear") or checked is None or (cars := result.get("cars")) is None:
            return "I can't verify whose vehicles are on the drive."
        when = local_when(checked)
        if not cars:
            return f"The driveway was empty at the last clear check, {when}."
        count = f"{cars} {'vehicle' if cars == 1 else 'vehicles'}"
        if not (owners := result["whose"]):
            return f"The last clear driveway check, {when}, showed {count}. I couldn't verify the owner."
        names = ", ".join(owners)
        rest = ""
        if len(owners) < cars:
            left = _unmatched(cars, result.get("description") or "", self.known())
            rest = (f" I couldn't match {'; '.join(left)} to anyone saved." if left
                    else " I couldn't verify the other owners.")
        return f"The last clear driveway check, {when}, showed {count}. The visible details match the saved entries for {names}.{rest}"

    def prompt_line(self) -> str | None:
        d = self.describe()
        if d.get("cars") is None or d.get("unclear"):
            return None
        what = "nothing parked" if not d["cars"] else f"{d['cars']} — {d['description']}" if d["description"] else str(d["cars"])
        if d.get("whose"):
            what += " (" + ", ".join(f"{w}'s" for w in d["whose"]) + ")"
        line = f"On the drive (last checked {d['checked']}): {what}."
        # 15 Nov: "what time did Kayleigh get back?" — the drive knew (15:12, her car arrived) but the voice only
        # saw what's parked now, so it looked at the gate camera and couldn't say
        rt = self._rt()
        timeline = getattr(rt, "timeline", None) if rt is not None else None
        last = timeline.since(7 * 24, ["drive"], 1) if timeline is not None else []
        if last and (when := dt_util.parse_datetime(last[0]["time"])) is not None:
            from .watches import local_when

            line += f" Last change: {last[0]['text']}, at {local_when(when)}."
        return line + (" For when a car came or went, sentient_timeline lists the drive's arrivals and departures; "
                       "for a fresh look, call sentient_look with the drive spot. Where is someone whose phone isn't "
                       "tracked: if a memory ties them to a car, say whether that car is on the drive, as a likely "
                       "sign rather than a fact.")
