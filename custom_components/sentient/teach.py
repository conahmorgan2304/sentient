"""Teach it by doing: "watch this", do it once by hand, and it's a routine.

Say "watch this", then dim the lights, put the TV on, shut the door. Say "that's it" and Sentient says what it saw,
asks what to call it, and saves it as one of the house's own routines (shortcuts.py) after a yes. The Voice routines page
has the same thing with buttons, and the two share one lesson: start by voice, finish on the page.

* **What counts.** Changes a person made: by voice, in the app, on a dashboard, or at the wall switch. What Sentient,
  an automation or an integration did meanwhile is left out. For settings that move by themselves (numbers, lists,
  anything marked as a device's own configuration) only a change somebody asked Home Assistant for counts.
* **Where it ends up.** Each device is set to how it was left, in the order it was first touched. Fiddling on the way
  doesn't matter, and something put back as it was is left out.
* **What it may hold.** The same rules as a skill (learned_skills.Checker): only devices the voice may use, never a lock,
  alarm, valve, garage door or gate, nothing on the never-touch or ask-first lists. They're checked again on every run,
  until an administrator edits the steps. A door or window shut, or a lock locked, during the lesson becomes a
  reminder: the routine says so if it's still open.
* **Who may teach.** The household, speakers included: a routine made here only ever runs when somebody asks for it, and
  can only do what that speaker could already have been asked to do one thing at a time. (Making an automation, which
  runs by itself, still needs a signed-in administrator.) Not guests, not a private room, and not a signed-in user who
  isn't an administrator.

No AI: plain rules in English, and one tool (`sentient_show_me`) for every other language. A lesson lives in memory only:
it stops watching after ten minutes, is forgotten half an hour later, and doesn't survive a restart. Nothing is listened
to unless a lesson is on. Setting: "Learn a routine by watching" (Settings → Mind), on by default. Off: a lesson in
progress is dropped and no new one starts; routines already saved are the household's, and stay.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import logging
import re
from typing import Any

from homeassistant.const import EVENT_CALL_SERVICE, EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er, llm
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import DOMAIN
from .learned_skills import Checker, Problem
from .llm_api import _Tool, _can_manage_house, _exposed, _household_private, _runtime
from .numeric import finite_float
from .self_repair import NEVER_COVERS
from .shortcuts import OPEN_CLASSES, _join, _norm

_LOGGER = logging.getLogger(__name__)

CONF_TEACH = "teach_by_showing"
DEFAULT = True
WATCH_FOR = 600  # seconds it watches for
KEEP_FOR = 1800  # seconds a finished lesson waits for a name
ANSWER_WITHIN = 90  # seconds a bare name or a bare yes still answers its question
CAUSED_WITHIN = 15  # seconds in which a device's own report belongs to the last request for it
MOST = 20  # devices in one routine
DEAD = ("unavailable", "unknown")

SIMPLE = {"switch", "input_boolean"}
ASKED_ONLY = {"number", "input_number", "select", "input_select"}  # these move by themselves
DOMAINS = {"light", "fan", "cover", "climate", "media_player", "humidifier", "vacuum"} | SIMPLE | ASKED_ONLY


# ----- how a device was left, and the steps that leave it like that ---------------------------------------------------
def look(state: State) -> dict[str, Any]:
    """What a routine could set on this device, as it is now."""
    a, domain, now = state.attributes, state.domain, state.state
    out: dict[str, Any] = {"state": now}
    if domain == "light" and now == "on":
        if (raw := finite_float(a.get("brightness"))) is not None:
            out["level"] = max(1, round(raw / 2.55))
        mode = str(a.get("color_mode") or "")
        if mode == "color_temp" and (kelvin := finite_float(a.get("color_temp_kelvin"))):
            out["white"] = int(kelvin)
        elif mode in ("hs", "xy", "rgb", "rgbw", "rgbww") and a.get("hs_color"):
            out["colour"] = [round(float(v), 1) for v in a["hs_color"]]
        if (effect := a.get("effect")) and str(effect).lower() not in ("none", "off", "solid"):
            out["effect"] = effect
    elif domain == "fan" and now == "on":
        if a.get("preset_mode"):
            out["preset"] = a["preset_mode"]
        elif a.get("percentage") is not None:
            out["level"] = a["percentage"]
    elif domain == "cover":
        out["state"] = {"opening": "open", "closing": "closed"}.get(now, now)
        if (position := finite_float(a.get("current_position"))) is not None and 0 < position < 100 and now not in ("opening", "closing"):
            out["level"] = int(position)
    elif domain == "climate":
        out |= {k: a[k] for k in ("temperature", "target_temp_low", "target_temp_high", "preset_mode") if a.get(k) is not None}
    elif domain == "humidifier":
        if now == "on" and a.get("humidity") is not None:
            out["level"] = a["humidity"]
    elif domain == "media_player":
        out["state"] = "off" if now in ("off", "standby") else "paused" if now == "paused" else "playing" if now in ("playing", "buffering") else "on"
        out |= {k: a[k] for k in ("source", "volume_level") if a.get(k) is not None and out["state"] != "off"}
    elif domain == "vacuum":
        out["state"] = "cleaning" if now == "cleaning" else "docked" if now in ("docked", "returning") else "other"
    return out


def _supports(state: State, feature: int) -> bool:
    try:
        return bool(int(state.attributes.get("supported_features") or 0) & feature)
    except (TypeError, ValueError):
        return False


def _do(entity_id: str, service: str, **data: Any) -> dict[str, Any]:
    return {"action": f"{entity_id.split('.', 1)[0]}.{service}", "target": {"entity_id": [entity_id]}, **({"data": data} if data else {})}


def steps_for(before: State, after: State, picked: bool = False) -> tuple[list[dict[str, Any]], str, str | None]:
    """(the steps, how it was left in words, why it can't be done when there are none)."""
    entity_id, domain, was, now = after.entity_id, after.domain, look(before), look(after)
    state = now["state"]
    if domain in SIMPLE or domain in ("light", "fan", "humidifier"):
        if state == "off":
            return [_do(entity_id, "turn_off")], "off", None
        if state != "on":
            return [], "", "I can't tell how it was left"
        level = now.get("level")
        if domain == "light":
            data = {**({"brightness_pct": level} if level is not None else {}), **({"color_temp_kelvin": now["white"]} if "white" in now else {}),
                    **({"hs_color": now["colour"]} if "colour" in now else {}), **({"effect": now["effect"]} if "effect" in now else {})}
            said = "on" + (f" at {level}%" if level is not None else "")
            if "effect" in now:
                said += f" with the {now['effect']} effect"
            elif "colour" in now:
                said += " in the colour you picked"
            elif "white" in now and was.get("white") != now["white"]:
                said += " in warm white" if now["white"] < 3500 else " in cool white"
            return [_do(entity_id, "turn_on", **data)], said, None
        if domain == "fan":
            if "preset" in now:
                return [_do(entity_id, "turn_on", preset_mode=now["preset"])], f"on, set to {now['preset']}", None
            return [_do(entity_id, "turn_on", **({"percentage": level} if level else {}))], "on" + (f" at {level}%" if level else ""), None
        if domain == "humidifier" and level is not None:
            return [_do(entity_id, "turn_on"), _do(entity_id, "set_humidity", humidity=level)], f"on at {level}%", None
        return [_do(entity_id, "turn_on")], "on", None
    if domain == "cover":
        if "level" in now and _supports(after, 4):
            return [_do(entity_id, "set_cover_position", position=now["level"])], f"{now['level']}% open", None
        if state in ("open", "closed"):
            return [_do(entity_id, "open_cover" if state == "open" else "close_cover")], state, None
        return [], "", "I can't tell how it was left"
    if domain == "climate":
        steps, said = [], []
        if state != was["state"]:
            steps.append(_do(entity_id, "set_hvac_mode", hvac_mode=state))
            said.append("off" if state == "off" else f"set to {state.replace('_', ' ')}")
        if state != "off":
            if now.get("preset_mode") != was.get("preset_mode") and now.get("preset_mode"):
                steps.append(_do(entity_id, "set_preset_mode", preset_mode=now["preset_mode"]))
                said.append(f"on {now['preset_mode']}")
            low, high = now.get("target_temp_low"), now.get("target_temp_high")
            changed = any(now.get(k) != was.get(k) for k in ("temperature", "target_temp_low", "target_temp_high"))
            if changed and now.get("temperature") is not None:
                steps.append(_do(entity_id, "set_temperature", temperature=now["temperature"]))
                said.append(f"at {now['temperature']:g} degrees")
            elif changed and low is not None and high is not None:
                steps.append(_do(entity_id, "set_temperature", target_temp_low=low, target_temp_high=high))
                said.append(f"between {low:g} and {high:g} degrees")
        return steps, " ".join(said), None if steps else "I can't tell how it was left"
    if domain == "media_player":
        if state == "off":
            return ([_do(entity_id, "turn_off")], "off", None) if _supports(after, 256) else ([], "", "it can't be switched off from here")
        steps, said, music = [], [], False
        if was["state"] == "off":
            if after.attributes.get("device_class") == "speaker" and state == "playing":
                music = True
            elif not _supports(after, 128):
                return [], "", "it can't be switched on from here"
            else:
                steps.append(_do(entity_id, "turn_on"))
                said.append("on")
        elif state == "paused" and was["state"] == "playing" and _supports(after, 1):
            steps.append(_do(entity_id, "media_pause"))
            said.append("paused")
        elif state == "playing" and was["state"] != "playing":
            music = True
        # the source a TV wakes on isn't something anyone picked
        if (picked or was["state"] != "off") and now.get("source") and now["source"] != was.get("source") and _supports(after, 2048):
            steps.append(_do(entity_id, "select_source", source=now["source"]))
            said.append(f"showing {now['source']}")
        if "volume_level" in now and "volume_level" in was and abs(now["volume_level"] - was["volume_level"]) >= 0.01 and _supports(after, 4):
            steps.append(_do(entity_id, "volume_set", volume_level=round(float(now["volume_level"]), 2)))
            said.append(f"at volume {round(float(now['volume_level']) * 100)}%")
        if not steps:
            return [], "", "I can't start the same thing playing again" if music else "I can't tell how it was left"
        return steps, ", ".join(said), None
    if domain == "vacuum":
        if state == "cleaning":
            return [_do(entity_id, "start")], "cleaning", None
        return ([_do(entity_id, "return_to_base")], "sent back to its dock", None) if state == "docked" else ([], "", "I can't tell how it was left")
    if domain in ("select", "input_select"):
        return [_do(entity_id, "select_option", option=state)], f"set to {state}", None
    if (value := finite_float(state)) is not None and domain in ("number", "input_number"):
        return [_do(entity_id, "set_value", value=value)], f"set to {value:g}", None
    return [], "", "I can't tell how it was left"


# ----- one lesson -----------------------------------------------------------------------------------------------------
@dataclass
class Seen:
    before: State
    after: State
    mine: bool = False  # a person changed it
    picked: bool = False  # somebody chose its source once it was on


@dataclass
class Lesson:
    started: float
    seen: dict[str, Seen] = field(default_factory=dict)
    shut: dict[str, Seen] = field(default_factory=dict)  # doors, windows, locks
    stage: str = "watching"  # then "naming", then "confirming"
    name: str = ""
    dropped: set[str] = field(default_factory=set)
    owner: tuple | None = None  # who was asked the last question
    asked: float = 0.0
    turn: str | None = None  # the turn the name was read back in: the yes has to come in a later one
    ended: float | None = None
    draft: dict[str, Any] | None = None  # what it saw, worked out once when the watching ends


# ----- what people say ------------------------------------------------------------------------------------------------
_SOFT = r"(?:(?:ok(?:ay)?|right|now|so|and|well|hey|please|sentient|can you|could you|i want you to|you can)[, ]+)*"
_TAIL = r"(?:[, ]+(?:now|then|please|carefully|closely|sentient|ok(?:ay)?|and learn(?: it| this)?|and remember(?: it| this)?))*[.! ]*"
_CALLED = r"(?:[,. ]+(?:and )?(?:it'?s called|call(?:ed)?(?: it| this)?|name it|for)[ ]+(?P<name>[\w' -]{2,60}?))?"
START = re.compile(rf"^{_SOFT}(?:watch (?:this|me|what i(?:'m| am)? do(?:ing)?|and learn|how i do (?:this|it))(?: do (?:this|it))?"
                   r"|learn (?:this|by watching(?: me)?|from (?:me|this|what i do))(?: routine)?"
                   r"|(?:let me|i'?ll|i'?m going to|i want to) (?:show|teach) you (?:how(?: to do (?:this|it))?|(?:a|this|another|my)(?: new)? routine|what (?:i|to) do)"
                   rf"|(?:start|begin) watching(?: me)?|learn a (?:new )?routine){_CALLED}{_TAIL}$", re.I)
FINISH = re.compile(rf"^{_SOFT}(?:(?:you can )?stop watching(?: me)?(?: now)?|(?:i'?ve |i have )?finished (?:showing|teaching) you(?: that| now)?"
                    r"|that'?s the (?:whole )?(?:routine|lot)|what did you (?:see|learn)|(?:save|keep) (?:that|this|it) as a routine"
                    rf"|(?:did you )?(?:got|get) (?:all )?that){_TAIL}\??$", re.I)
FINISH_SHORT = re.compile(rf"^{_SOFT}(?:that'?s (?:it|all|everything|me done|done)|(?:i'?m |all )?(?:done|finished)|i(?:'ve| have) finished){_TAIL}$", re.I)
STOP = re.compile(rf"^{_SOFT}(?:never ?mind|forget (?:it|that|about it)|cancel(?: (?:it|that))?|don'?t (?:save|bother|keep)(?: (?:it|that|with it))?"
                  rf"|scrap (?:it|that)|stop|leave it|nothing){_TAIL}$", re.I)
CALL_IT = re.compile(rf"^(?:no[, ]+)?{_SOFT}(?:let'?s )?(?:call(?: it| this| that)?|name (?:it|this)|(?:save|keep) (?:it|this|that) as|it'?s called|"
                     r"the name(?: is|'s)|how about|make it) (?P<name>.+?)(?:[, ]+please)?[.!]*$", re.I)
DROP = re.compile(rf"^(?:no[, ]+|yes[, ]+(?:but )?)?{_SOFT}(?:leave (?:out )?|not |without |skip |drop |remove |take out |forget |except )(?:the )?(?P<what>.+?)"
                  r"(?: out| off)?(?:[, ]+please)?[.!]*$", re.I)
YES = re.compile(r"^(?:yes|yeah|yep|yup|aye|ok(?:ay)?|sure|please do|go (?:on|ahead)|do it|save it|perfect|lovely|that'?s (?:right|fine|it|great)|sounds good)"
                 r"(?:[ ,]+(?:please|thanks|thank you|save it|do it|go ahead|that'?s (?:right|fine|great)|sentient))*[.!]*$", re.I)
NO = re.compile(r"^(?:no|nope|nah)(?:[ ,]+(?:thanks|thank you|don'?t(?: save it)?|leave it|sentient))*[.!]*$", re.I)
# a sentence that is plainly something else, so it isn't taken for a name
_OTHER = re.compile(r"\?$|^(?:what|who|when|where|why|how|which|is|are|was|did|does|do|can|could|will|would|should|have|has|tell|remind|show|ask"
                    r"|turn|switch|set|put|open|close|shut|dim|play|stop|pause|lock|unlock|add|start|run|make)\b", re.I)


class Teacher:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], shortcuts: Any, rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self.shortcuts = shortcuts
        self._rt = rt_getter
        self.lesson: Lesson | None = None
        self._unsubs: list[Callable[[], None]] = []
        self._timer: Callable[[], None] | None = None
        self._asked: dict[str, tuple[float, str | None]] = {}  # device -> when it was last asked to change, and by what
        self._automatic: set[str] = set()  # contexts an automation runs in
        shortcuts.taught = self

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_TEACH, DEFAULT))

    def configure(self) -> None:
        if not self.enabled:
            self.cancel()

    @callback
    def async_stop(self) -> None:
        self.cancel()

    @staticmethod
    def _now() -> float:
        return dt_util.utcnow().timestamp()

    def _guests(self) -> bool:
        rt = self._rt()
        return rt is None or bool(rt.speech.guest_mode)

    # ----- watching ---------------------------------------------------------------------------
    def start(self, name: str = "") -> None:
        self.cancel()
        self.lesson = Lesson(self._now(), name=name)
        bus = self.hass.bus
        self._unsubs = [bus.async_listen(EVENT_STATE_CHANGED, self._changed), bus.async_listen(EVENT_CALL_SERVICE, self._service),
                        bus.async_listen("automation_triggered", self._automation)]
        self._timer = async_call_later(self.hass, WATCH_FOR, self._long_enough)

    def _unlisten(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        if self._timer is not None:
            self._timer()
            self._timer = None
        self._asked, self._automatic = {}, set()

    def cancel(self) -> bool:
        had, self.lesson = self.lesson is not None, None
        self._unlisten()
        return had

    @callback
    def _automation(self, event: Event) -> None:
        self._automatic.add(event.context.id)

    def _cause(self, context: Context) -> str | None:
        """"asked" (someone asked Home Assistant for it), "hand" (the device itself reported it), or None: not a person."""
        from .own import is_own

        if is_own(self.hass, context) or {context.id, context.parent_id} & self._automatic:
            return None
        if context.user_id:
            return "asked"
        ledger = getattr(getattr(self._rt(), "brain", None), "ledger", None)
        cause = ledger.cause_of(context)[0] if ledger is not None else "device" if context.parent_id is None else None
        return {"voice": "asked", "person": "asked", "device": "hand"}.get(cause)

    @callback
    def _service(self, event: Event) -> None:
        """Many devices report a change a little later, under a context of their own: remember who asked for it."""
        domain = event.data.get("domain")
        if domain not in DOMAINS and domain != "homeassistant":
            return
        from .focus import current_request
        from .own import is_own
        from .verify import targets

        data = dict(event.data.get("service_data") or {})
        found = targets(self.hass, domain, event.data.get("service") or "", data)
        if domain == "homeassistant":
            raw = data.get("entity_id")
            found = [raw] if isinstance(raw, str) else [e for e in raw or () if isinstance(e, str)]
        cause = self._cause(event.context)
        if cause == "hand" or (cause is None and current_request.get() and not is_own(self.hass, event.context)
                               and not {event.context.id, event.context.parent_id} & self._automatic):
            cause = "asked" if current_request.get() else None  # nobody at the switch calls a service: an integration did
        for entity_id in found:
            self._asked[entity_id] = (self._now(), cause)

    @callback
    def _changed(self, event: Event) -> None:
        lesson, old, new = self.lesson, event.data.get("old_state"), event.data.get("new_state")
        if lesson is None or lesson.stage != "watching" or old is None or new is None or new.state in DEAD:
            return
        shuts = new.domain == "lock" or (new.domain == "binary_sensor" and new.attributes.get("device_class") in OPEN_CLASSES) or (
            new.domain == "cover" and new.attributes.get("device_class") in NEVER_COVERS)
        if not shuts and new.domain not in DOMAINS:
            return
        if self._guests():
            self.cancel()  # a guest's evening isn't the household's lesson
            return
        if old.state in DEAD:
            if not shuts and new.domain == "media_player" and new.attributes.get("device_class") == "tv" and look(new)["state"] != "off":
                lesson.seen.setdefault(new.entity_id, Seen(old, new, True))
            return
        if look(old) == look(new):
            return
        if shuts:
            lesson.shut.setdefault(new.entity_id, Seen(old, new)).after = new
            return
        entry = er.async_get(self.hass).async_get(new.entity_id)
        if entry is not None and entry.platform == DOMAIN:
            return
        cause = self._cause(new.context)
        if cause == "hand" and (asked := self._asked.get(new.entity_id)) and self._now() - asked[0] <= CAUSED_WITHIN:
            cause = asked[1]
        if cause == "hand" and (new.domain in ASKED_ONLY or (entry is not None and entry.entity_category is not None)):
            cause = None
        seen = lesson.seen.setdefault(new.entity_id, Seen(old, old))
        if cause is not None:
            seen.after, seen.mine = new, True
            was, now = look(old), look(new)
            seen.picked |= cause == "asked" and was["state"] != "off" and now.get("source") != was.get("source")
        elif not seen.mine:
            seen.before = seen.after = new  # not a person: it's simply how things were

    async def _long_enough(self, _now: Any) -> None:
        self._timer = None
        lesson = self.lesson
        if lesson is None or lesson.stage != "watching":
            return
        draft = self.finish()
        if not draft["steps"]:
            self.cancel()
            return
        rt = self._rt()
        if rt is not None and not rt.speech.guest_mode:
            try:
                await rt.speech.async_say("I've stopped watching, as it's been ten minutes. Say \"what did you see\" to save it as a routine.",
                                          "normal", None, source="teach")
            except Exception:  # noqa: BLE001 - it's on the page either way
                _LOGGER.debug("Couldn't say that the lesson ended", exc_info=True)

    # ----- what it saw ------------------------------------------------------------------------
    def _refused(self, entity_id: str, again: bool = True) -> str | None:
        """Why this device can't be in a routine made here, in words to say. None: it can."""
        from .ask_label import asks_first
        from .never import blocked
        from .self_repair import sensitive

        if sensitive(self.hass, entity_id):
            return "locks, alarms, gates and garage doors are never part of one"
        if blocked(self.hass, entity_id):
            return "it's on the never-touch list"
        if asks_first(self.hass, self.options, entity_id):
            return "it's set to ask first"
        if again and not _exposed(self.hass, entity_id):
            return "it isn't shared with the voice"
        members = getattr(self.hass.states.get(entity_id), "attributes", {}).get("entity_id")
        if isinstance(members, (list, tuple)):
            return next((why for m in members if isinstance(m, str) and (why := self._refused(m, False))), None)
        return None

    def finish(self) -> dict[str, Any]:
        """Stop watching and work out what was seen, once."""
        lesson = self.lesson
        assert lesson is not None
        if lesson.draft is None:
            draft = self._draft(lesson)
            if not draft["steps"]:  # nothing to keep yet: carry on watching
                return draft
            lesson.draft, lesson.stage, lesson.ended = draft, "naming", self._now()
            self._unlisten()
            self._timer = async_call_later(self.hass, KEEP_FOR, self._forget)
        return self.shown()

    @callback
    def _forget(self, _now: Any) -> None:
        self._timer = None
        self.cancel()

    def _draft(self, lesson: Lesson) -> dict[str, Any]:
        steps, left, remind = [], [], []
        changed = {e: s for e, s in lesson.seen.items() if s.mine and look(s.before) != look(s.after)}
        for entity_id, seen in list(changed.items()):  # a group stands aside for the members that moved with it
            members = seen.after.attributes.get("entity_id")
            if isinstance(members, (list, tuple)) and (moved := [m for m in members if m in changed]):
                if all(self._refused(m) is None for m in moved) or self._refused(entity_id):
                    changed.pop(entity_id)
                else:
                    for m in moved:
                        changed.pop(m, None)
        for entity_id, seen in changed.items():
            name = seen.after.name
            if why := self._refused(entity_id):
                left.append({"name": name, "why": why})
                continue
            if seen.before.state in DEAD:
                left.append({"name": name, "why": "it can't be switched on from here"})
                continue
            actions, said, why = steps_for(seen.before, seen.after, seen.picked)
            if actions:
                try:
                    Checker(self.hass, self.options, set()).check(actions)
                except Problem as err:
                    actions, why = [], str(err)
            if not actions:
                left.append({"name": name, "why": why or "I can't do it"})
            elif len(steps) >= MOST:
                left.append({"name": name, "why": f"{MOST} devices is the most one routine can have"})
            else:
                steps.append({"entity": entity_id, "name": name, "said": said, "actions": actions})
        for entity_id, seen in lesson.shut.items():
            now = self.hass.states.get(entity_id)
            if now is None:
                continue
            closed = {"lock": "locked", "cover": "closed", "binary_sensor": "off"}[now.domain]
            if seen.before.state != closed and now.state == closed and _exposed(self.hass, entity_id):
                remind.append({"entity": entity_id, "name": now.name, "lock": now.domain == "lock"})
            elif now.domain != "binary_sensor" and seen.before.state == closed != now.state:
                left.append({"name": now.name, "why": "locks, alarms, gates and garage doors are never part of one"})
        return {"steps": steps, "left_out": left, "remind": remind}

    def shown(self) -> dict[str, Any]:
        """What it saw, without what they've asked to leave out."""
        lesson = self.lesson
        if lesson is None:
            return {"steps": [], "left_out": [], "remind": []}
        draft = lesson.draft or self._draft(lesson)
        return {**draft, "steps": [s for s in draft["steps"] if s["entity"] not in lesson.dropped],
                "remind": [r for r in draft["remind"] if r["entity"] not in lesson.dropped]}

    def said(self, draft: dict[str, Any]) -> str:
        parts = [f"I saw {_join([f"the {_lower(s['name'])} {s['said']}" for s in draft['steps']])}."]
        if draft["remind"]:
            shut = [f"the {_lower(r['name'])}" for r in draft["remind"]]
            parts.append(f"I won't shut or lock {_join(shut)}, but I'll tell you if {'it is' if len(shut) == 1 else 'they are'} still open.")
        by_why: dict[str, list[str]] = {}
        for item in draft["left_out"]:
            by_why.setdefault(item["why"], []).append(f"the {_lower(item['name'])}")
        for why, names in by_why.items():
            parts.append(f"I've left out {_join(names)}, because {why}.")
        return " ".join(parts)

    def leave_out(self, what: str) -> list[str]:
        """Take out whatever answers to these words. Returns their names; nothing when it isn't clear which."""
        lesson = self.lesson
        words = _norm(what)
        if lesson is None or lesson.draft is None or not words:
            return []
        shown = self.shown()
        items = shown["steps"] + shown["remind"]
        found = [i for i in items if i["entity"] == what or _norm(i["name"]) == words]
        found = found or [i for i in items if set(words.split()) <= set(_norm(i["name"]).split())]
        if len(found) != 1:
            return []
        lesson.dropped.add(found[0]["entity"])
        return [found[0]["name"]]

    # ----- a name, and a yes ------------------------------------------------------------------
    def _same(self, name: str) -> Any:
        return next((s for s in self.shortcuts.items.values() if _norm(name) in s.names()), None)

    def propose(self, name: str, turn: str | None = None) -> str | None:
        """Take this name. Returns why not, in words, or None."""
        lesson = self.lesson
        name = re.sub(r"\s+", " ", name).strip(" .,!?\"'“”")
        if lesson is None or lesson.draft is None:
            return "I'm not learning a routine at the moment."
        if not self.shown()["steps"]:
            return "There's nothing left in it to save."
        if not _norm(name) or len(name) > 60 or len(name.split()) > 7:
            return "I need a short name for it, just a few words."
        if (same := self._same(name)) is not None and not same.taught:
            return f"There's already a routine called {same.name}, so I need another name."
        lesson.name, lesson.stage, lesson.turn = name[0].upper() + name[1:], "confirming", turn
        return None

    def save(self, turn: str | None = None) -> dict[str, Any]:
        """Keep it. Only after propose(), and never in the turn that proposed it."""
        lesson = self.lesson
        if not self.enabled:
            return {"error": "Learning by watching is switched off."}
        if lesson is None or lesson.stage != "confirming" or not lesson.name:
            return {"error": "There's nothing waiting to be saved."}
        if turn is not None and turn == lesson.turn:
            return {"error": "The yes has to come from the person, after the name was read back."}
        shown = self.shown()
        actions = [a for s in shown["steps"] for a in s["actions"]]
        if why := self.problems(actions):  # the house may have changed since
            return {"error": f"I can't save it: {why}"}
        same = self._same(lesson.name)
        if same is not None and not same.taught:
            return {"error": f"There's already a routine called {same.name}, so I need another name."}
        try:
            item = self.shortcuts.upsert({**({"id": same.id} if same else {}), "name": lesson.name, "actions": actions,
                                          "remind": [r["entity"] for r in shown["remind"]], "taught": {"learned": dt_util.utcnow().isoformat()}})
        except ValueError as err:
            return {"error": str(err)}
        self.cancel()
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("mode", f"{'Learned again' if same else 'New routine'}: {item.name}",
                            "learned by watching: " + "; ".join(f"{s['name']} {s['said']}" for s in shown["steps"]))
        return {"saved": item.name, "id": item.id}

    def problems(self, actions: list[dict[str, Any]]) -> str | None:
        """Why these steps may not run as the house is now, or None."""
        try:
            Checker(self.hass, self.options, set()).check(actions)
        except Problem as err:
            return str(err)
        except Exception as err:  # noqa: BLE001 - an odd shape is a no, never a crash
            return f"its steps don't make sense ({err})"
        return None

    # ----- a turn of conversation, in English -------------------------------------------------
    def waiting(self, owner: tuple | None) -> bool:
        """Whether a bare name or yes from here answers the question just asked."""
        lesson = self.lesson
        return bool(lesson is not None and lesson.draft is not None and owner is not None and lesson.owner == owner
                    and self._now() - lesson.asked <= ANSWER_WITHIN)

    def _ask(self, owner: tuple, text: str) -> tuple[str, bool]:
        assert self.lesson is not None
        self.lesson.owner, self.lesson.asked = owner, self._now()
        return text, True

    def _confirm(self, owner: tuple, name: str, turn: str | None, first: str = "") -> tuple[str, bool]:
        if why := self.propose(name, turn):
            return self._ask(owner, f"{first} {why} What shall I call it?".strip())
        assert self.lesson is not None
        again = self._same(self.lesson.name)
        return self._ask(owner, f"{first} {self.lesson.name}. ".lstrip() + (
            "I already know one by that name. Shall I replace it?" if again else "Shall I save it?"))

    def turn(self, text: str, owner: tuple, turn: str | None, *, may: bool, busy: bool) -> tuple[str, bool] | None:
        """(what to say, whether to keep listening), or None when this isn't about a lesson."""
        text = " ".join((text or "").replace("’", "'").split())
        lesson, waiting = self.lesson, self.waiting(owner)
        started = START.match(text)
        if started and not busy:
            if not may:
                return "Only the household's administrators can teach me a routine.", False
            name = (started["name"] or "").strip()
            self.start(name)
            return "I'm watching. Do what you'd like me to learn, then say \"that's it\".", False
        if lesson is None or not may:
            return None
        if lesson.stage == "watching":
            called = re.match(rf"^{_SOFT}(?:that'?s it[, ]+)?(?:call (?:it|this|that)|(?:save|keep) (?:it|this|that) as) (?P<name>.+?)[.!]*$", text, re.I)
            if re.match(rf"^{_SOFT}(?:never ?mind (?:the|that) routine|(?:stop|cancel) (?:the )?(?:lesson|learning)|don'?t (?:learn|watch) (?:this|that|me)){_TAIL}$", text, re.I):
                self.cancel()
                return "Okay, I've stopped watching and kept nothing.", False
            if not (FINISH.match(text) or called or (FINISH_SHORT.match(text) and not busy)):
                return None
            draft = self.finish()
            if not draft["steps"]:
                nothing = "I haven't seen anything change that I can do again."
                return f"{nothing if not draft['left_out'] else self._only_left(draft)} I'm still watching, so carry on, or say \"stop the lesson\".", False
            if name := (called["name"] if called and not re.fullmatch(r"a routine", called["name"], re.I) else lesson.name):
                return self._confirm(owner, name, turn, self.said(draft))
            return self._ask(owner, f"{self.said(draft)} What shall I call it?")
        # the watching is over: a name, something to leave out, or a yes
        if FINISH.match(text):
            return self._ask(owner, f"{self.said(self.shown())} " + (f"Shall I save it as {lesson.name}?" if lesson.stage == "confirming" else "What shall I call it?"))
        if (called := CALL_IT.match(text)) and (waiting or re.match(r"^(?:no[, ]+)?(?:call|name|save|keep)\b", text, re.I)) and not (busy and not waiting):
            if not _OTHER.search(called["name"]) or called["name"].lower() not in ("it", "that"):
                return self._confirm(owner, called["name"], turn)
        if not waiting:
            return None
        if STOP.match(text) or NO.match(text):
            self.cancel()
            return "Okay, I haven't saved it.", False
        if lesson.stage == "confirming" and YES.match(text):
            saved = self.save(turn)
            if "error" in saved:
                return saved["error"], False
            return f"Saved. Ask for \"{saved['saved']}\" whenever you want it.", False
        if drop := DROP.match(text):
            if gone := self.leave_out(drop["what"]):
                if not self.shown()["steps"]:
                    self.cancel()
                    return f"That was all there was, so I haven't saved anything without the {_lower(gone[0])}.", False
                return self._ask(owner, f"I've left out the {_lower(gone[0])}. " + (f"Shall I save {lesson.name}?" if lesson.stage == "confirming" else "What shall I call it?"))
            return self._ask(owner, "I'm not sure which one you mean. Which device should I leave out?")
        if lesson.stage == "naming":
            if YES.match(text):
                return self._ask(owner, "What shall I call it?")
            if not _OTHER.search(text) and len(text.split()) <= 5:
                return self._confirm(owner, re.sub(r"^(?:u[hm]+|er+|maybe|just)[, ]+|[, ]+please[.!]*$", "", text, flags=re.I), turn)
        lesson.asked = 0  # they've moved on: a later "yes" is to something else
        return None

    @staticmethod
    def _only_left(draft: dict[str, Any]) -> str:
        return " ".join(f"I saw the {_lower(i['name'])}, but {i['why']}." for i in draft["left_out"][:3])

    # ----- the page ---------------------------------------------------------------------------
    def summary(self) -> dict[str, Any]:
        lesson = self.lesson
        if lesson is None:
            return {"enabled": self.enabled, "stage": None}
        shown = self.shown()
        return {"enabled": self.enabled, "stage": "watching" if lesson.stage == "watching" else "naming", "name": lesson.name,
                "steps": [{k: s[k] for k in ("entity", "name", "said")} for s in shown["steps"]],
                "remind": [{k: r[k] for k in ("entity", "name")} for r in shown["remind"]], "left_out": shown["left_out"]}


def _lower(name: str) -> str:
    """A device's name inside a sentence: "Hallway light" -> "hallway light", "TV" and "LED strip" as they are."""
    name = re.sub(r"^the ", "", name, flags=re.I)
    first = name.split(" ", 1)[0]
    return name if first[1:] != first[1:].lower() or len(first) == 1 else name[0].lower() + name[1:]


class ShowMeTool(_Tool):
    acts = True
    name = "sentient_show_me"
    description = (
        "Learn a routine by watching the person do it by hand once: 'watch this', 'let me show you a routine'. action start: "
        "say you're watching and that they should say when they've finished. action finish when they have: gives what was seen "
        "and what was left out with why; read it all back and ask what to call it. action leave_out with device takes one "
        "thing out. action name with name: then ask whether to save it. action save only after a clear yes in their next "
        "turn. action cancel drops it. The saved routine runs only when somebody asks for it by name. Never say it's saved "
        "before the tool returns saved. Not for something that should happen by itself (that's an automation)."
    )
    parameters = vol.Schema({vol.Required("action"): vol.In(["start", "finish", "leave_out", "name", "save", "cancel"]),
                             vol.Optional("name"): str, vol.Optional("device"): str})

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> Any:
        rt = _runtime(hass)
        teacher = getattr(rt, "teacher", None)
        if teacher is None or not teacher.enabled:
            return {"error": "Learning by watching is switched off in Settings."}
        if _household_private(hass, llm_context) or not await _can_manage_house(hass, llm_context):
            return {"error": "Only the household can teach it a routine, not guests or a private room."}
        a, turn = tool_input.tool_args, getattr(llm_context.context, "id", None)
        if a["action"] == "start":
            teacher.start(a.get("name") or "")
            return {"watching": True, "for_minutes": WATCH_FOR // 60}
        if teacher.lesson is None:
            return {"error": "It isn't watching anything: start first."}
        if a["action"] == "cancel":
            return {"cancelled": teacher.cancel()}
        if a["action"] == "save":
            from .focus import current_request
            from .voice_locale import answer

            said = (current_request.get() or "").strip()
            if not (YES.match(said) or answer(said, llm_context.language) == "yes"):
                return {"error": "The person hasn't plainly said yes to saving it: ask them."}
            return teacher.save(turn)
        if a["action"] == "leave_out" and not teacher.leave_out(a.get("device") or ""):
            return {"error": "No single device in it has that name: ask which one they mean."}
        if a["action"] == "name" and (why := teacher.propose(a.get("name") or "", turn)):
            return {"error": why}
        shown = teacher.finish() if a["action"] == "finish" else teacher.shown()
        out = {"read_back": [f"{s['name']}: {s['said']}" for s in shown["steps"]], "left_out": shown["left_out"],
               "will_remind_if_open": [r["name"] for r in shown["remind"]]}
        if not shown["steps"]:
            return {**out, "next": "Nothing it can do again was seen. It's still watching."}
        return {**out, **({"name": teacher.lesson.name} if teacher.lesson.stage == "confirming" else {}),
                "next": "Ask whether to save it under that name." if teacher.lesson.stage == "confirming" else "Read this back and ask what to call it."}
