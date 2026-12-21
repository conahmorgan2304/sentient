"""The volume of the speaker being spoken to: "volume 3", "turn the volume down", "a bit louder".

20 Dec, live: "Volume 3" said to the living room speaker went to the AI, which set it to 3%. The next few answers could
hardly be heard and the speaker was restarted to find out why. People count a speaker's volume from one to ten, so
"volume 3" is 30%. A number over ten, or one said with "percent", is a percentage.

Part of the instant commands (local_commands.py) and under the same switch, with its own tick in "Instant commands can
also". Only the speaker that heard the command is changed, through its own volume control, with the checks every voice
command gets: shared with Assist, not on the never-touch list, allowed for this person and not labelled "ask first".
The level is read back before saying it changed. When something else is playing in the room, "the volume" could mean
that instead, so it's left to the AI. English wording; other languages go to the AI as before. Nothing is stored.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import re
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .delivery import _level, playing_nearby, volume_control

_LOGGER = logging.getLogger(__name__)

STEP, SMALL_STEP = 10, 5  # percentage points for "louder" and "a bit louder"
QUIETEST = 5  # stepping down never makes the voice silent: then it couldn't be heard saying so
SETTLE = 2.0  # seconds the speaker has to report its new level
CALL_TIMEOUT = 5
SLACK = 2  # percentage points: speakers round

AT = "Volume is at {b}%."
NOT_YET = "I asked for volume {b}%, but the speaker hasn't confirmed it yet."
TEMPLATES = (AT, NOT_YET)

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_NUMBER = rf"(?P<level>\d{{1,3}}|{'|'.join(_WORDS)})(?P<percent> ?(?:%|percent|per cent))?"
_THE = r"(?:(?:the|your) )?(?:speaker )?volume"
_SET = (
    re.compile(rf"(?:(?:set|turn|put|change|make) )?{_THE}(?: (?:up|down))? (?:to|at) {_NUMBER}"),
    re.compile(rf"(?:(?:set|turn|put|change|make) )?{_THE} {_NUMBER}"),
)
_SMALL = r"(?P<small>(?: just)? (?:a bit|a little|a little bit|slightly))?"
_STEPS = (
    re.compile(rf"(?:turn|put) {_THE} (?P<way>up|down){_SMALL}"),
    re.compile(rf"(?:turn|put) (?P<way>up|down) {_THE}{_SMALL}"),
    re.compile(rf"{_THE} (?P<way>up|down){_SMALL}"),
    re.compile(rf"(?:turn|put) yourself (?P<way>up|down){_SMALL}"),
    re.compile(r"(?:(?:speak|talk|be) )?(?P<small>(?:a bit|a little|a little bit|slightly) )?(?P<way>louder|quieter)"),
)
_POLITE = re.compile(r"^(?:(?:please|can you|could you|will you) )+|(?:,? please)$")


@dataclass(frozen=True)
class Ask:
    level: int | None = None  # a percentage
    step: int = 0  # or percentage points up or down


def request(text: str) -> Ask | None:
    """What a plain volume command asks for, or None when it isn't one."""
    said = " ".join((text or "").casefold().strip().rstrip(".!?").replace(",", " ,").split()).replace(" ,", ",")
    said = _POLITE.sub("", _POLITE.sub("", said)).strip()
    for pattern in _SET:
        if (match := pattern.fullmatch(said)) is None:
            continue
        number = _WORDS.get(match["level"]) or int(match["level"])
        if not match["percent"] and number <= 10:
            number *= 10
        return Ask(level=number) if 1 <= number <= 100 else None  # nought is mute: the AI can ask what's meant
    for pattern in _STEPS:
        if (match := pattern.fullmatch(said)) is not None:
            size = SMALL_STEP if match["small"] else STEP
            return Ask(step=size if match["way"] in ("up", "louder") else -size)
    return None


def speaker_of(hass: HomeAssistant, satellite_id: str | None, device_id: str | None) -> str | None:
    """An entity on the device that heard this, to find its volume control from."""
    if satellite_id and er.async_get(hass).async_get(satellite_id) is not None:
        return satellite_id
    if not device_id:
        return None
    entries = er.async_entries_for_device(er.async_get(hass), device_id)
    # only a voice speaker: a phone or a browser also has a device, and no volume of its own to talk about
    return next((e.entity_id for e in entries if e.domain == "assist_satellite"), None)


def control_for(hass: HomeAssistant, options: dict[str, Any], speaker: str | None) -> tuple[str, str] | None:
    """The speaker's own volume control, when a voice command may use it and it's plain which volume is meant."""
    from .ask_label import asks_first
    from .llm_api import _exposed
    from .never import blocked

    control = volume_control(hass, speaker) if speaker else None
    if (control is None or _level(hass, control) is None or not _exposed(hass, control[1]) or blocked(hass, control[1])
            or asks_first(hass, options, control[1]) or playing_nearby(hass, [speaker])):
        return None
    return control


async def async_run(hass: HomeAssistant, control: tuple[str, str], ask: Ask, context: Context) -> tuple[int, bool]:
    """Set the level once and read it back: (the percentage asked for, whether the speaker reports it)."""
    kind, entity_id = control
    before = round((_level(hass, control) or 0) * 100)
    want = ask.level if ask.level is not None else max(min(before, QUIETEST), min(100, before + ask.step))

    def there() -> bool:
        level = _level(hass, control)
        return level is not None and abs(level * 100 - want) <= SLACK

    changed = asyncio.Event()

    @callback
    def _changed(event: Event) -> None:
        if event.data.get("entity_id") == entity_id and there():
            changed.set()

    unsub = hass.bus.async_listen(EVENT_STATE_CHANGED, _changed)
    try:
        if kind == "media_player":
            domain, service, data = "media_player", "volume_set", {"volume_level": round(want / 100, 2)}
        else:
            top = float(hass.states.get(entity_id).attributes.get("max", 100) or 100)
            domain, service, data = "number", "set_value", {"value": round(want / 100 * top)}
        try:
            async with asyncio.timeout(CALL_TIMEOUT):
                await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True,
                                               context=context)
        except Exception:  # noqa: BLE001 - it can raise after acting: never retried or handed to the AI
            _LOGGER.debug("Volume change for %s did not return cleanly", entity_id, exc_info=True)
        if not there():
            try:
                async with asyncio.timeout(SETTLE):
                    await changed.wait()
            except TimeoutError:
                pass
    finally:
        unsub()
    return want, there()
