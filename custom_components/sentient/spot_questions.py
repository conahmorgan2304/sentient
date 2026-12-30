"""Plain questions about a saved camera spot: "Is there a car on the driveway?"

A house's own spots are places a camera can see, not Home Assistant devices, so an AI that goes looking for a sensor
finds nothing and says so (#515). A short question about what is at a saved spot right now is answered by looking
through its camera. Anything else (the past, a device, a room without a spot) is left to the conversation agent.
"""
from __future__ import annotations

import re

from .voice_locale import clean

# Said and shown when the only thing in the way is Home Assistant's own exposure switch
CAMERA_NOT_SHARED = ("I'm not allowed to look through that camera. To allow it, expose the camera to Assist in "
                     "Home Assistant's Voice assistants settings.")

# What a picture can settle. Devices ("is the light on in the garden?") and named people are left out on purpose.
_THINGS = (r"(?:any ?one|any ?body|some ?one|some ?body|anything|something|people|persons?|visitors?|child|children|kids|"
           r"cars?|vans?|trucks?|lorry|lorries|vehicles?|motorbikes?|motorcycles?|bikes?|bicycles?|caravans?|trailers?|"
           r"parcels?|packages?|box|boxes|bags?|bins?|animals?|cats?|dogs?|birds?|fox|foxes|snow|leaves)")
_SOME = r"(?:(?:a|an|any|some|one) (?:(?!light |alarm |sensor |battery )[^\W\d_]+ ){0,2}|the )?"
_HOW = r"(?: (?:still|currently|now|parked|left|sitting|standing|waiting|lying|out|visible))*"
_PLACE = (r" (?:on|in|at|by|near|outside|inside|around|under|behind|next to|in front of) (?:the |my |our )?{names}"
          r"(?: (?:(?:right )?now|at the moment|at present|currently))?(?: please)?")
_ASKS = (
    r"(?:(?:is|are) (?:there )?(?:still )?|can you see |do you see )" + _SOME + _THINGS + _HOW + _PLACE,
    r"any(?: (?:other|more))? " + _THINGS + _HOW + _PLACE,
    r"(?:any ?one|any ?body|anything)" + _HOW + _PLACE,
    r"(?:please )?(?:(?:can|could) you )?(?:please )?(?:check|see|look) (?:if|whether) (?:there(?: is|'s|s| are) )?"
    + _SOME + _THINGS + r"(?: (?:is|are))?" + _HOW + _PLACE,
    r"how many " + _THINGS + r" (?:are|can you see|do you see)(?: there)?" + _HOW + _PLACE,
    r"what(?: is|'s|s)(?: (?:there|happening|going on|parked|visible))?" + _PLACE,
    r"is (?:the |my |our )?{names} (?:still )?(?:empty|clear|free|full|blocked|occupied)"
    r"(?: (?:(?:right )?now|at the moment|at present|currently))?(?: please)?",
)
_SAME_PLACE = {"drive": "driveway", "driveway": "drive"}
_OWNER_ASK = re.compile(
    r"(?:is|are|can you see|do you see) (?:still )?"
    r"(?:(?P<owner>[^ ]+(?: [^ ]+){0,3})'s|(?P<relative>my|your|our|their|his|her)) "
    r"(?:cars?|vans?|vehicles?|trucks?) (?:still |currently |parked )*"
    r"(?:(?P<extra>[^ ]+) )?(?:on|in|at|by|near|outside|inside) (?:the |my |our )?"
    r"(?P<place>.+?)(?: (?:(?:right )?now|at the moment|currently))?(?: please)?"
)


def owner_question(text, spots, driveway=None):
    """Identify a single named-area vehicle question and the exact transcribed owner, if usable."""
    from .focus import history_request

    asked = clean(text)
    if not (match := _OWNER_ASK.fullmatch(asked)) or history_request(asked):
        return None
    place = match['place']
    names = _names(spots)
    if place in names or place in _SAME_PLACE:
        # Stray words next to the vehicle may be a transcription error. Never guess which name was intended.
        return names.get(place, driveway), (match['owner'] or "") if not match['extra'] else ""
    return None


def _names(spots) -> dict[str, dict | None]:
    """Every way of saying a saved spot. One that two spots share picks neither."""
    found: dict[str, dict | None] = {}
    for spot in spots.listing() if spots is not None else ():
        for label in {clean(n).removeprefix("the ") for n in (spot["name"], *spot["also_called"].split(","))} - {""}:
            found[label] = None if label in found else spot
    for said, other in _SAME_PLACE.items():
        if said not in found and other in found:
            found[said] = found[other]
    return found


def requested(text: str | None, spots) -> dict | None:
    """The saved spot a plain question about what is there now names, else None."""
    if plan := _plain_request(text, spots):
        return plan[0]
    return None


def _plain_request(text, spots, driveway=None):
    if not text:
        return None
    from .focus import history_request

    said = clean(text)
    if history_request(said):
        return None
    names = _names(spots)
    for place in _SAME_PLACE:
        names.setdefault(place, driveway)
    either = "(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + ")"
    for pattern in _ASKS:
        if match := re.fullmatch(pattern.replace("{names}", either), said):
            return names[match[1]], None
    return None


def spot_request(text, spots, driveway=None):
    """A self-contained camera question; a missing spot still requires a cropped view."""
    if plan := owner_question(text, spots, driveway) or _plain_request(text, spots, driveway):
        return plan
    from .drive import asks_for_vehicle_owner

    if text and asks_for_vehicle_owner(text) and len(scoped := mentioned(text, spots)) == 1:
        return scoped[0], ""
    return None


def mentioned(text: str | None, spots) -> tuple[dict, ...]:
    """The distinct, unambiguous spots named in a present request, in order of mention."""
    if not text or spots is None:
        return ()
    from .focus import history_request, schedule_request
    from .sessions import COMMAND

    if COMMAND.search(text) or history_request(text) or schedule_request(text):
        return ()
    names = _names(spots)
    if not names:
        return ()
    pattern = r"(?<!\w)(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")(?!\w)"
    found = {}
    for match in re.finditer(pattern, clean(text)):
        if spot := names[match[0]]:
            found[spot['name']] = spot
    return tuple(found.values())


def named(text: str | None, spots) -> dict | None:
    """The single spot named in a present request, if there is one."""
    found = mentioned(text, spots)
    return found[0] if len(found) == 1 else None


async def async_answer(hass, rt, text, context, device_id, language, *, current=lambda: True, needs_exposure=True,
                       satellite_id=None):
    """Look at the spot the question names: (what to say, the receipt for the look). None when it isn't such a question."""
    spots = getattr(rt, "spots", None)
    drive = getattr(rt, "drive", None)
    watches = getattr(rt, "watches", None)
    plan = spot_request(text, spots, drive.spot() if drive is not None else None)
    if plan is None or watches is None:
        return None
    spot, owner = plan
    from . import phrases
    from .camera_reply import CAMERA_CHANGED, CameraCheck
    from .drive import VEHICLE_CLARIFY
    from .llm_api import _entity_read_permission, _exposed
    from .request_evidence import CROP_FAILED, privacy_stamp
    from .voice_id import private_history

    stamp = privacy_stamp(rt)

    def allowed():
        return current() and privacy_stamp(rt) == stamp and not private_history(rt, device_id, satellite_id=satellite_id)

    await phrases.async_load(hass, language)
    if not allowed():
        return phrases.label(CAMERA_CHANGED, language), None
    if spot is None:
        return phrases.label(CROP_FAILED, language), None
    camera = spot["camera"]
    allowed_to_read = await _entity_read_permission(hass, context)
    if not allowed() or hass.states.get(camera) is None or not allowed_to_read(camera):
        return phrases.label(CAMERA_CHANGED, language), None
    if needs_exposure and not _exposed(hass, camera):
        return phrases.label(CAMERA_NOT_SHARED, language), None
    receipt = CameraCheck()

    def readable(entity_id):
        return allowed_to_read(entity_id) and (not needs_exposure or _exposed(hass, entity_id))

    try:
        await watches.async_look(camera, text, spot["name"], target_entity=camera, fresh=True, receipt=receipt,
                                 allowed=allowed, readable=readable, language=language, vehicle_owner=owner)
    except Exception:  # noqa: BLE001 - the receipt says exactly how far the check got
        pass
    usable = allowed() and readable(camera) and receipt.usable()
    return receipt.text(disclose=usable, language=language), receipt if usable and receipt.proof != VEHICLE_CLARIFY else None
