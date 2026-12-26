"""Truth check before speaking: an AI-written sentence about a device's state is checked against the house first.

The briefing and the voice's replies are written by the AI from facts gathered moments, or hours, earlier. Live
14 Dec the morning briefing said the purifier "remains active" when it had been off since the night before. Here
every plain statement about one device, such as "the back door is open" or "the purifier remains on", is checked
against what Home Assistant reports right now. A statement that doesn't match is put right before it's said ("The
back door is closed."). The same parser as the nightly self-grading is used (`grading.claims`).

It's deliberately narrow, so it never corrects something that was true:

- Only English text is checked, because the sentence patterns are English.
- Only exposed devices are checked: lights, switches, fans, locks, covers, and door, window and gate sensors.
- Also the heating's setting and whether it's on, a room's temperature, and "all the lights are off" or "all the
  doors are closed" (26 Dec: these went out unchecked).
- Only one device in one plain present-tense sentence. Questions, "if", "was", "earlier" and negations are left
  alone.
- A device whose state changed in the last 30 seconds is left alone, because it may still be catching up with what
  was just asked.
- Unknown and unavailable readings are left alone.

No AI and no switch: it's a reliability fix. Each correction is noted on the Mind page under "Where the voice went
wrong", as something put right before it was said.
"""
from __future__ import annotations

from datetime import timedelta
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

SETTLE = timedelta(seconds=30)
_SENTENCE = re.compile(r".+?(?:[.!?]+(?=\s|$)|$)\s*", re.S)  # "19.5" isn't the end of one
_UNKNOWN = {"unknown", "unavailable", ""}
# what "on" means for each kind of thing, in words
_OPEN = {"on": "open", "off": "closed"}
# "Yes." or "No." on its own before a statement that's put right would now say the opposite: it goes too
_ANSWER = re.compile(r"(?:yes|yep|yeah|no|nope)[.!]?", re.I)


def _english(language: str | None) -> bool:
    return not language or str(language).lower().replace("_", "-").split("-")[0] == "en"


def _word(entity_id: str, state: str) -> str | None:
    domain = entity_id.split(".", 1)[0]
    if domain == "binary_sensor":
        return _OPEN.get(state)
    if domain in ("cover", "lock"):
        return state.replace("_", " ")
    if domain in ("light", "switch", "fan"):
        return state if state in ("on", "off") else None
    return None


def _named(name: str) -> str:
    """'Back Door' -> 'The back door'; a name that's someone's ("Sam's lamp") keeps its capitals."""
    name = re.sub(r"\s+(sensor|contact|state)$", "", name.strip(), flags=re.I)
    if re.search(r"'s\b|’s\b", name) or name.lower().startswith("the "):
        return name[0].upper() + name[1:]
    return "The " + name.lower()


def _differs(hass: HomeAssistant, entity_id: str, expected: str, now) -> str | None:
    """The sentence to say instead, when the house says otherwise and has done for a while."""
    state = hass.states.get(entity_id)
    if state is None or state.state in _UNKNOWN or state.state == expected:
        return None
    if now - state.last_changed < SETTLE:
        return None  # still catching up with what was just asked, maybe: leave it
    if state.state.endswith("ing"):
        return None  # opening, closing, locking: on its way, so leave what was said

    word = _word(entity_id, state.state)
    if word is None:
        return None
    return f"{_named(state.name or entity_id)} is {word}."


_HEATING = re.compile(r"\b(?:the )?(?P<name>[\w' ]*?\b(?:heating|thermostat|boiler)) is (?:still |now |currently )?(?:"
                      r"(?P<word>on|off|running)\b|set (?:to|at) (?P<set>\d+(?:\.\d+)?) ?(?:°|degrees))", re.I)
_WARMTH = re.compile(r"\b(?:(?:the )?(?P<a>[\w' ]{2,40}?) is (?:currently |now |at |about |around )*(?P<x>-?\d+(?:\.\d+)?) ?(?:°|degrees)"
                     r"|it's (?:currently |now |about |around )*(?P<y>-?\d+(?:\.\d+)?) ?(?:°\s*[CF]?|degrees)(?: celsius)? in (?:the )?(?P<b>[\w' ]{2,40}))", re.I)
_ALL = re.compile(r"\b(?:all (?:of )?(?:the |your |our )?(?P<kind>lights|doors|windows)(?: and (?P<too>doors|windows))? are (?P<verb>off|closed|shut)"
                  r"|(?:none of the|no) (?P<none>lights|doors|windows) are (?P<verb2>on|open))\b", re.I)


def _house_differs(hass: HomeAssistant, sentence: str, now) -> tuple[str, str] | None:
    """The heating, a room's temperature, or all of the lights, doors or windows: what to say instead, and about what."""
    from .acting import exposed
    from .grading import _SKIP

    low = sentence.replace("’", "'").strip()
    if _SKIP.search(low):
        return None
    if match := _ALL.search(low):
        kinds = [k.lower() for k in (match["kind"] or match["none"], match["too"]) if k]
        wrong = []
        for state in hass.states.async_all(("light", "binary_sensor")):
            kind = ("lights" if state.domain == "light" else "windows" if state.attributes.get("device_class") == "window"
                    else "doors" if state.attributes.get("device_class") in ("door", "garage_door", "opening") else "")
            if (kind in kinds and state.state == "on" and now - state.last_changed >= SETTLE and exposed(hass, state.entity_id)
                    and not isinstance(state.attributes.get("entity_id"), (list, tuple))):
                wrong.append(state)
        if not wrong or len(wrong) > 6:
            return None
        names = [_named(s.name) if i == 0 else "the " + _named(s.name).removeprefix("The ") for i, s in enumerate(wrong)]
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return f"{listed} {'is' if len(names) == 1 else 'are'} {'on' if kinds == ['lights'] else 'open'}.", wrong[0].entity_id
    if match := _HEATING.search(low):
        name = match["name"].strip().lower().removeprefix("the ")
        heaters = [s for s in hass.states.async_all("climate") if exposed(hass, s.entity_id) and s.state not in _UNKNOWN]
        named = [s for s in heaters if s.name.lower() == name] or (heaters if name in ("heating", "central heating", "thermostat", "boiler") else [])
        if len(named) != 1 or now - named[0].last_changed < SETTLE or now - named[0].last_updated < SETTLE:
            return None
        state, action = named[0], named[0].attributes.get("hvac_action")
        target = state.attributes.get("temperature")
        spoken = _named(state.name)
        if match["set"]:
            if not isinstance(target, (int, float)) or abs(target - float(match["set"])) < 0.6:
                return None
            return f"{spoken} is set to {target:g} degrees.", state.entity_id
        if match["word"].lower() == "off" and state.state != "off" and action in ("heating", "preheating"):
            return f"{spoken} is on.", state.entity_id
        if match["word"].lower() != "off" and state.state == "off":
            return f"{spoken} is off.", state.entity_id
        if match["word"].lower() == "running" and action in ("idle", "off"):
            return f"{spoken} isn't running at the moment.", state.entity_id
        return None
    if match := _WARMTH.search(low):
        return _room_differs(hass, match["a"] or match["b"], float(match["x"] or match["y"]), now)
    return None


def confirmed(hass: HomeAssistant, sentence: str) -> bool:
    """Whether the house itself bears out a sentence about the heating's setting or a room's temperature right now."""
    from .acting import exposed

    low = sentence.replace("’", "'")
    if (match := _HEATING.search(low)) and match["set"]:
        targets = [s.attributes.get("temperature") for s in hass.states.async_all("climate") if exposed(hass, s.entity_id)]
        return any(isinstance(t, (int, float)) and abs(t - float(match["set"])) < 0.6 for t in targets)
    if match := _WARMTH.search(low):
        reading = _room_reading(hass, match["a"] or match["b"], dt_util.utcnow())
        return reading is not None and any(abs(v - float(match["x"] or match["y"])) <= 1 for v in reading[1].values())
    return False


def _room_differs(hass: HomeAssistant, name: str, said: float, now) -> tuple[str, str] | None:
    from .temperature import CELSIUS, FAHRENHEIT

    found = _room_reading(hass, name, now)
    if found is None or any(abs(value - said) <= 1 for value in found[1].values()):
        return None
    room, values, entity_id = found
    unit = FAHRENHEIT if said > 45 else CELSIUS
    return f"The {room.lower()} is {round(values[unit], 1):g}{unit}.", entity_id


def _room_reading(hass: HomeAssistant, name: str, now) -> tuple[str, dict[str, float], str] | None:
    """(the room, its temperature in both units, the sensor), when one shared sensor reports it."""
    from .acting import exposed
    from .household_facts import STALE_READING, _only_sensor, _reading
    from .room_heating_history import _named_area, _room_temperature
    from .temperature import CELSIUS, FAHRENHEIT

    area = _named_area(hass, name.strip().lower().removeprefix("the "))
    if area is None:
        return None
    source = _room_temperature(hass, area, lambda _e: True)
    state = hass.states.get(source.entity if source else _only_sensor(hass, area, lambda _e: True) or "")
    if state is None or not exposed(hass, state.entity_id) or now - getattr(state, "last_reported", state.last_updated) > STALE_READING:
        return None
    values = {unit: value for unit in (CELSIUS, FAHRENHEIT) if (value := _reading(state, unit)) is not None}
    return (area.name, values, state.entity_id) if values else None


def check(hass: HomeAssistant, text: str, language: str | None = None) -> tuple[str, list[dict[str, str]]]:
    """(the text with each wrong device statement put right, [{said, fixed, entity_id}])."""
    if not text or not _english(language):
        return text, []
    from .grading import _candidates, claims

    try:
        candidates = _candidates(hass)
    except KeyError:  # Home Assistant's exposure settings aren't loaded (start-up): nothing to check against
        return text, []
    now = dt_util.utcnow()
    out: list[str] = []
    fixes: list[dict[str, str]] = []
    for sentence in _SENTENCE.findall(text):
        found = claims(hass, sentence, candidates, live=True)
        fixed = _differs(hass, *found[0], now) if len(found) == 1 else None
        entity_id = found[0][0] if fixed else ""
        if fixed is None and not found:
            fixed, entity_id = _house_differs(hass, sentence, now) or (None, "")
        if fixed is None:
            out.append(sentence)
            continue
        fixes.append({"said": sentence.strip(), "fixed": fixed, "entity_id": entity_id})
        if out and _ANSWER.fullmatch(out[-1].strip()):
            out.pop()
        out.append(fixed + (" " if sentence != sentence.rstrip() else ""))
    if not fixes:
        return text, []
    return "".join(out).strip(), fixes


def note(rt: Any, fixes: list[dict[str, str]], where: str, asked: str = "") -> None:
    """Note each correction on the Mind page (never in guest mode: what was said stays out of the record)."""
    reliability = getattr(rt, "reliability", None)
    if not fixes or reliability is None or getattr(getattr(rt, "speech", None), "guest_mode", False):
        return
    for fix in fixes:
        reliability.add_put_right(asked=asked or where, said=fix["said"], detail=f"said instead: {fix['fixed']}")
