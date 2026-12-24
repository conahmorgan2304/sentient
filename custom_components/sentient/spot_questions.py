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


def _names(spots) -> dict[str, dict]:
    """Every way of saying a saved spot. One that two spots share picks neither."""
    found: dict[str, dict] = {}
    shared: set[str] = set()
    for spot in spots.listing():
        for label in {clean(n).removeprefix("the ") for n in (spot["name"], *spot["also_called"].split(","))} - {""}:
            if label in found:
                shared.add(label)
            found[label] = spot
    for said, other in _SAME_PLACE.items():
        if said not in found and other in found and other not in shared:
            found[said] = found[other]
    return {label: spot for label, spot in found.items() if label not in shared}


def requested(text: str | None, spots) -> dict | None:
    """The saved spot a plain question about what is there now names, else None."""
    if not text or spots is None or not (names := _names(spots)):
        return None
    from .focus import history_request

    said = clean(text)
    if history_request(said):
        return None
    either = "(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + ")"
    for pattern in _ASKS:
        if match := re.fullmatch(pattern.replace("{names}", either), said):
            return names[match[1]]
    return None


def named(text: str | None, spots) -> dict | None:
    """A spot named in a request that isn't a command or about the past, in any language: the camera can help."""
    if not text or spots is None:
        return None
    from .focus import history_request, schedule_request
    from .sessions import COMMAND

    if COMMAND.search(text) or history_request(text) or schedule_request(text):
        return None
    return spots.spots.get(spots.find_any(text) or "")


async def async_answer(hass, rt, text, context, device_id, language, *, current=lambda: True, needs_exposure=True):
    """Look at the spot the question names: (what to say, the receipt for the look). None when it isn't such a question."""
    spot = requested(text, getattr(rt, "spots", None))
    watches = getattr(rt, "watches", None)
    if spot is None or watches is None:
        return None
    from . import phrases
    from .camera_reply import CameraCheck
    from .llm_api import _entity_read_permission, _exposed
    from .request_evidence import privacy_stamp
    from .voice_id import private_history

    camera = spot["camera"]
    allowed_to_read = await _entity_read_permission(hass, context)
    if hass.states.get(camera) is None or not allowed_to_read(camera):
        return None
    await phrases.async_load(hass, language)
    if needs_exposure and not _exposed(hass, camera):
        return phrases.label(CAMERA_NOT_SHARED, language), None
    stamp = privacy_stamp(rt)
    receipt = CameraCheck()

    def allowed():
        return current() and privacy_stamp(rt) == stamp and not private_history(rt, device_id)

    def readable(entity_id):
        return allowed_to_read(entity_id) and (not needs_exposure or _exposed(hass, entity_id))

    try:
        await watches.async_look(camera, text, spot["name"], target_entity=camera, fresh=True, receipt=receipt,
                                 allowed=allowed, readable=readable, language=language)
    except Exception:  # noqa: BLE001 - the receipt says exactly how far the check got
        pass
    usable = allowed() and readable(camera) and receipt.usable()
    return receipt.text(disclose=usable, language=language), receipt if usable else None
