"""Skills Sentient builds for itself: asked for something it can't do, it works out how, tries it safely and shows you.

A skill is one of the house's own routines (shortcuts.py), so it's run, listed, edited and deleted like any other. What's
added here is where it comes from and how it's kept honest:

1. **Working it out.** The AI is given the request, the devices the voice may use and the actions this house really has, and
   writes the steps and the answer.
2. **Checking.** Every step against a short list of what a skill may do: only named devices the voice may use, nothing
   with a lock, alarm, valve, garage door or gate, nothing on the never-touch or ask-first lists, no scripts,
   automations or commands, and templates that can only read those same devices.
3. **A trial run that touches nothing.** Each step is worked through against the house as it is now. Reading steps really
   read; anything that would change something is only written down. A problem goes back to the AI, three tries at most.
4. **A yes.** It waits with the other ideas (ideas.py), saying exactly what it would do. An administrator's yes saves it.
5. **Keeping count.** Each run is checked. Twice wrong in a row and it stops, works out a mended version and asks again.

The checks in 2 are made again on every run, since the house may have changed. AI: only when asked to learn something,
or once a night for one thing it couldn't answer that day.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
import json
import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util
from jinja2 import TemplateError, nodes
import voluptuous as vol

from .const import CONF_AI_TASK_ENTITY, CONF_SMART_AI, DOMAIN
from .shortcuts import Shortcut, _norm

_LOGGER = logging.getLogger(__name__)

CONF_LEARN_SKILLS = "learn_skills"
KIND = "skill"
TRIES = 3
A_DAY = 6  # times a day it may be asked to learn something
MAX_STEPS = 40
MAX_SECONDS = 3600  # waits in one skill, all together
SLOWEST_TRANSITION = 30  # seconds; many bulbs cut a longer one short, and nothing can stop or check it
QUICK = 5  # longer than this and it carries on by itself while the reply is given
WRONG_IN_A_ROW = 2
MEND_AGAIN = timedelta(days=7)
MAX_DEVICES = 90

# What a skill may do. Anything that only reads is really done in the trial run.
CHANGES = {"light", "switch", "fan", "cover", "climate", "media_player", "humidifier", "vacuum", "input_boolean",
           "input_number", "input_select", "input_button", "number", "select", "scene"}
READS = {"weather.get_forecasts", "calendar.get_events", "todo.get_items", "recorder.get_statistics"}
ADDS = {"todo.add_item"}
FUNCTIONS = {"states", "state_attr", "is_state", "is_state_attr", "has_value"}  # their device must be written out
PLAIN = {"now", "utcnow", "today_at", "as_timestamp", "as_datetime", "as_local", "timedelta", "time_since", "time_until",
         "float", "int", "range", "min", "max", "sum", "average", "median", "iif", "is_number", "dict", "namespace",
         "strptime", "bool", "zip", "set", "repeat", "loop"}
FILTERS = {"default", "d", "int", "float", "round", "sum", "min", "max", "list", "length", "count", "join", "map", "select",
           "selectattr", "reject", "rejectattr", "sort", "first", "last", "lower", "upper", "title", "capitalize", "trim",
           "replace", "abs", "timestamp_custom", "timestamp_local", "as_timestamp", "as_datetime", "as_local", "average",
           "median", "unique", "slice", "batch", "items", "dictsort", "multiply", "add", "string", "iif", "reverse", "bool",
           "is_number", "regex_replace", "regex_findall", "groupby", "tojson", "to_json"}
TESTS = {"defined", "undefined", "none", "equalto", "eq", "ne", "gt", "ge", "lt", "le", "in", "number", "string", "mapping",
         "sequence", "greaterthan", "lessthan", "odd", "even", "true", "false", "search", "match", "is_number", "boolean",
         "datetime"}
NUMBER_WORDS = {word: str(i) for i, word in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
SMALL_WORDS = {"the", "a", "an", "to", "my", "our", "in", "of", "for", "it", "and", "please", "can", "could", "you", "over", "next", "till", "until", "slowly"}
CONDITIONS = {"state", "numeric_state", "template", "time", "sun", "and", "or", "not"}
WHERE = {"entity_id", "device_id", "area_id", "label_id", "floor_id"}
_ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")

STRUCTURE = {
    "possible": {"description": "true when this can be done with the devices and actions listed", "required": True,
                 "selector": {"boolean": {}}},
    "why_not": {"description": "When it can't: what is missing, in one plain sentence. Else empty", "required": True,
                "selector": {"text": {}}},
    "name": {"description": "A short name to ask for it by, two to four words", "required": True, "selector": {"text": {}}},
    "other_names": {"description": "Other ways someone would ask for it, comma separated", "required": True,
                    "selector": {"text": {}}},
    "details": {"description": "Details it must be told each time, one per line as 'name: what it is'. Usually empty",
                "required": True, "selector": {"text": {"multiline": True}}},
    "steps": {"description": "The steps, as a JSON list of Home Assistant script steps. [] when it only answers",
              "required": True, "selector": {"text": {"multiline": True}}},
    "answer": {"description": "What to say when it's done, one or two short sentences. May be a Home Assistant template",
               "required": True, "selector": {"text": {"multiline": True}}},
}


class Problem(Exception):
    """Something in a skill that isn't allowed or doesn't work, in words the AI and a person can both use."""


def _is_template(value: Any) -> bool:
    return isinstance(value, str) and ("{{" in value or "{%" in value)


class Checker:
    """What a skill may do, and what it would do. One is made for each check."""

    def __init__(self, hass: HomeAssistant, options: dict[str, Any], details: set[str]) -> None:
        self.hass = hass
        self.options = options
        self.known = set(details)  # names a template may use: its details, and what earlier steps set
        self.steps = 0
        self.changes = False  # whether any step changes something, not only reads

    # ----- devices ----------------------------------------------------------------------------
    def readable(self, entity_id: str) -> str:
        from .llm_api import _exposed

        if self.hass.states.get(entity_id) is None:
            from .skills import closest

            near = closest(self.hass, entity_id)
            raise Problem(f"there's no {entity_id}" + (f"; the nearest is {near}" if near and _exposed(self.hass, near) else ""))
        if not _exposed(self.hass, entity_id):
            raise Problem(f"{entity_id} isn't shared with the voice")
        return entity_id

    def changeable(self, entity_id: str) -> str:
        from .ask_label import asks_first
        from .never import blocked
        from .self_repair import sensitive

        self.readable(entity_id)
        if sensitive(self.hass, entity_id):
            raise Problem(f"{entity_id} is a lock, alarm, valve, garage door or gate, which a skill may never change")
        if blocked(self.hass, entity_id):
            raise Problem(f"{entity_id} is on the never-touch list")
        if asks_first(self.hass, self.options, entity_id):
            raise Problem(f"{entity_id} is set to ask first, so a skill can't change it")
        if entity_id.startswith("scene."):
            for inside in self.hass.states.get(entity_id).attributes.get("entity_id") or []:
                if sensitive(self.hass, inside) or blocked(self.hass, inside) or asks_first(self.hass, self.options, inside):
                    raise Problem(f"{entity_id} changes {inside}, which a skill may not")
        return entity_id

    # ----- templates --------------------------------------------------------------------------
    def template(self, text: str) -> None:
        """Only reads named devices, and does sums and wording. Everything else is refused."""
        try:
            tree = Template(text, self.hass)._env.parse(text)
        except TemplateError as err:
            raise Problem(f"this template doesn't work: {text[:120]} ({err})") from err
        called = {id(c.node) for c in tree.find_all(nodes.Call)}
        names = list(tree.find_all(nodes.Name))
        made = {n.name for n in names if n.ctx != "load"}
        if hidden := made & set(tree.environment.globals):  # its own name mustn't stand in for one of Home Assistant's
            raise Problem(f"{sorted(hidden)[0]} can't be used as a name in a template")
        unknown = {n.name for n in names if n.ctx == "load"} - made - self.known - PLAIN - FUNCTIONS
        if unknown:
            raise Problem(f"a template uses {', '.join(sorted(unknown))}, which isn't a detail, an earlier result or allowed")
        if any(True for _ in tree.find_all((nodes.Include, nodes.Import, nodes.FromImport, nodes.Extends))):
            raise Problem("templates can't bring in other templates")
        for name in names:
            if name.name in FUNCTIONS and name.ctx == "load" and id(name) not in called:
                raise Problem(f"use {name.name}('domain.name') with one device's id written out")
        for call in tree.find_all(nodes.Call):
            if isinstance(call.node, nodes.Name) and call.node.name in FUNCTIONS:
                first = call.args[0] if call.args else None
                if not isinstance(first, nodes.Const) or not isinstance(first.value, str) or not _ENTITY.match(first.value):
                    raise Problem(f"{call.node.name}() needs one device's id written out")
                self.readable(first.value)
        for used in tree.find_all((nodes.Filter, nodes.Test)):
            allowed = FILTERS if isinstance(used, nodes.Filter) else TESTS
            if used.name not in allowed:
                raise Problem(f"the template {'filter' if allowed is FILTERS else 'test'} {used.name} isn't allowed")
            if used.name in ("map", "select", "reject", "selectattr", "rejectattr"):
                at = 0 if used.name in ("map", "select", "reject") else 1
                if len(used.args) > at:
                    named = used.args[at]
                    if not isinstance(named, nodes.Const) or named.value not in (FILTERS if used.name == "map" else TESTS):
                        raise Problem(f"{used.name} can only use a plain filter or test")

    def values(self, value: Any) -> None:
        """Every template inside some data; and no device tucked away in it."""
        if isinstance(value, dict):
            for key, v in value.items():
                if key in WHERE or _is_template(key):
                    raise Problem("which devices goes in target, not inside the data")
                self.values(v)
        elif isinstance(value, list):
            for v in value:
                self.values(v)
        elif _is_template(value):
            self.template(value)

    # ----- steps ------------------------------------------------------------------------------
    def targets(self, step: dict[str, Any], change: bool) -> list[str]:
        found: list[str] = []
        for where in (step.get("target") or {}, step.get("data") or {}, step):
            if not isinstance(where, dict):
                raise Problem("target and data must each be an object")
            if extra := (WHERE - {"entity_id"}) & set(where):
                raise Problem(f"name each device with entity_id, not {sorted(extra)[0]}")
            ids = where.get("entity_id")
            if ids is None:
                continue
            for entity_id in ids if isinstance(ids, list) else str(ids).split(","):
                entity_id = str(entity_id).strip()
                if not _ENTITY.match(entity_id):
                    raise Problem("write each device's id out; it can't be all, or worked out by a template")
                found.append((self.changeable if change else self.readable)(entity_id))
        return list(dict.fromkeys(found))

    def condition(self, cond: Any) -> None:
        if isinstance(cond, str):
            if not _is_template(cond):
                raise Problem(f"I can't use the condition {cond}")
            return self.template(cond)
        if isinstance(cond, list):
            for c in cond:
                self.condition(c)
            return None
        kind = cond.get("condition") if isinstance(cond, dict) else None
        if kind not in CONDITIONS:
            raise Problem(f"a skill can't use the condition {kind or cond}")
        if kind in ("and", "or", "not"):
            return self.condition(cond.get("conditions") or [])
        for key, value in cond.items():
            if key == "entity_id":
                self.targets({"entity_id": value}, change=False)
            elif _is_template(value):
                self.template(value)
        return None

    def check(self, steps: Any) -> None:
        if not isinstance(steps, list):
            raise Problem("the steps must be a list")
        for step in steps:
            self.steps += 1
            if self.steps > MAX_STEPS:
                raise Problem(f"that's more than {MAX_STEPS} steps")
            if not isinstance(step, dict):
                raise Problem("each step must be an object")
            self.step(step)

    def step(self, step: dict[str, Any]) -> None:
        if service := step.get("action") or step.get("service"):
            return self.action(step, service)
        if "delay" in step:
            return None if not _is_template(step["delay"]) else self.template(step["delay"])
        if "variables" in step:
            for key, value in dict(step["variables"]).items():
                self.values(value)
                self._name(key)
            return None
        if "if" in step:
            self.condition(step["if"])
            self.check(step.get("then") or [])
            return self.check(step.get("else") or [])
        if "choose" in step:
            for option in step["choose"] if isinstance(step["choose"], list) else [step["choose"]]:
                self.condition(option.get("conditions") or [])
                self.check(option.get("sequence") or [])
            return self.check(step.get("default") or [])
        if "repeat" in step:
            loop = step["repeat"]
            if not isinstance(loop, dict) or not isinstance(loop.get("count"), int) or not 1 <= loop["count"] <= 60:
                raise Problem("repeat needs a count between 1 and 60")
            if set(loop) - {"count", "sequence"}:
                raise Problem("repeat can only have a count and a sequence")
            return self.check(loop.get("sequence") or [])
        if "condition" in step:
            return self.condition(step)
        raise Problem(f"a skill can't have a step with {', '.join(sorted(map(str, step)))}")

    def _name(self, key: Any) -> None:
        if not isinstance(key, str) or not re.match(r"^[a-z][a-z0-9_]*$", key) or key in FUNCTIONS | PLAIN:
            raise Problem(f"{key} can't be used as a name")
        self.known.add(key)

    def action(self, step: dict[str, Any], service: Any) -> None:
        if not isinstance(service, str) or not _ENTITY.match(service):
            raise Problem("write each action out; it can't be worked out by a template")
        domain, name = service.split(".", 1)
        if domain not in CHANGES and service not in READS | ADDS:
            raise Problem(f"a skill may not use {service}")
        if not self.hass.services.has_service(domain, name):
            raise Problem(f"there's no action {service} in this house")
        if name in ("reload", "apply", "create", "delete"):
            raise Problem(f"a skill may not use {service}")
        data = step.get("data") or {}
        self.changes = self.changes or service not in READS
        targets = self.targets(step, change=service not in READS)
        if service == "recorder.get_statistics":
            ids = data.get("statistic_ids")
            for entity_id in ids if isinstance(ids, list) else [ids]:
                self.readable(str(entity_id))
        elif not targets:
            raise Problem(f"{service} needs a device in target")
        elif any(t.split(".", 1)[0] != domain for t in targets):
            raise Problem(f"{service} only works on {domain} devices")
        self.values({k: v for k, v in data.items() if k != "entity_id"})
        if extra := set(step) - {"action", "service", "target", "data", "entity_id", "response_variable", "alias", "metadata"}:
            raise Problem(f"an action can't have {', '.join(sorted(extra))}")
        if service in READS and not step.get("response_variable"):
            raise Problem(f"{service} needs a response_variable")
        if step.get("response_variable"):
            self._name(step["response_variable"])


class Trial:
    """Work a skill through against the house as it is, without changing anything."""

    def __init__(self, hass: HomeAssistant, details: dict[str, Any]) -> None:
        self.hass = hass
        self.values: dict[str, Any] = dict(details)
        self.does: list[str] = []
        self.seconds = 0.0
        self.read = 0

    def render(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self.render(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.render(v) for v in value]
        if not _is_template(value):
            return value
        try:
            return Template(value, self.hass).async_render(self.values, limited=False, strict=True)
        except Exception as err:  # noqa: BLE001 - whatever the template did wrong, in words
            raise Problem(f"this didn't work: {value[:160]} ({err})") from err

    async def holds(self, cond: Any) -> bool:
        from homeassistant.helpers import condition as conditions

        for one in cond if isinstance(cond, list) else [cond]:
            if isinstance(one, str):
                if str(self.render(one)).lower() not in ("true", "1", "yes", "on"):
                    return False
                continue
            try:
                checked = await conditions.async_validate_condition_config(self.hass, cv.CONDITION_SCHEMA(one))
                test = await conditions.async_from_config(self.hass, checked)
                result = test(self.hass, self.values) if callable(test) else test.async_check(variables=self.values)
            except Exception as err:  # noqa: BLE001
                raise Problem(f"this condition didn't work: {json.dumps(one, default=str)[:160]} ({err})") from err
            if not result:
                return False
        return True

    async def run(self, steps: list[dict[str, Any]]) -> bool:
        """False once a condition stops it. Both sides of a choice are worked through, so neither hides a fault."""
        for step in steps:
            if service := step.get("action") or step.get("service"):
                await self.action(step, service)
            elif "delay" in step:
                wait = self.render(step["delay"])
                try:
                    seconds = cv.time_period(wait if isinstance(wait, dict) else str(wait) if ":" in str(wait) else float(wait)).total_seconds()
                except (vol.Invalid, ValueError, TypeError) as err:
                    raise Problem(f"I can't wait for {wait}") from err
                self.seconds += seconds
                if self.seconds > MAX_SECONDS:
                    raise Problem(f"it would take more than {MAX_SECONDS // 60} minutes")
                self.does.append(f"wait {_long(seconds)}")
            elif "variables" in step:
                for key, value in step["variables"].items():
                    self.values[key] = self.render(value)
            elif "if" in step:
                now = await self.holds(step["if"])
                await self.either([(step.get("then") or [], now), (step.get("else") or [], not now)])
            elif "choose" in step:
                options = step["choose"] if isinstance(step["choose"], list) else [step["choose"]]
                sides, taken = [], False
                for option in options:
                    now = not taken and await self.holds(option.get("conditions") or [])
                    taken = taken or now
                    sides.append((option.get("sequence") or [], now))
                await self.either([*sides, (step.get("default") or [], not taken)])
            elif "repeat" in step:
                count = step["repeat"]["count"]
                before, waited = len(self.does), self.seconds
                self.values["repeat"] = {"index": 1, "first": True, "last": count == 1}
                await self.run(step["repeat"].get("sequence") or [])
                self.values["repeat"] = {"index": count, "first": count == 1, "last": True}
                once, self.does = self.does[before:], self.does[:before]
                each = self.seconds - waited
                await self.run(step["repeat"].get("sequence") or [])  # the last time round, for what it comes to
                last, self.does = self.does[before:], self.does[:before]
                self.seconds = waited + each * count
                if self.seconds > MAX_SECONDS:
                    raise Problem(f"it would take more than {MAX_SECONDS // 60} minutes")
                self.does.append(f"{count} times: {', '.join(once)}" + (f" (ending with {', '.join(last)})" if last != once else ""))
                self.values.pop("repeat", None)
            elif "condition" in step and not await self.holds(step):
                self.does.append("only go on if its condition is met (it isn't now)")
        return True

    async def either(self, sides: list[tuple[list[dict[str, Any]], bool]]) -> None:
        """What would happen now is what's kept for the answer; the other side is still tried."""
        keep, seconds, most = dict(self.values), self.seconds, self.seconds
        after = keep
        for steps, now in sides:
            if not steps:
                continue
            self.values, self.seconds, before = dict(keep), seconds, len(self.does)
            await self.run(steps)
            words = self.does[before:]
            self.does = self.does[:before] + ([f"{'as things are now' if now else 'otherwise'}: {', '.join(words)}"] if words else [])
            most = max(most, self.seconds)
            if now:
                after = self.values
        self.values, self.seconds = after, most

    async def action(self, step: dict[str, Any], service: str) -> None:
        domain, name = service.split(".", 1)
        data = {**(step.get("data") or {}), **(step.get("target") or {})}
        if step.get("entity_id"):
            data["entity_id"] = step["entity_id"]
        data = self.render(data)
        handler = self.hass.services.async_services_for_domain(domain).get(name)
        if handler is not None and handler.schema is not None:
            try:
                handler.schema(dict(data))
            except vol.Invalid as err:
                raise Problem(f"{service} wouldn't accept that: {err}") from err
        try:
            slow = float(data.get("transition") or 0)
        except (TypeError, ValueError):
            slow = 0
        if slow > SLOWEST_TRANSITION:
            raise Problem(f"a transition of {_long(slow)} can't be relied on or stopped. Use a repeat of small steps with a delay "
                          "between them, each only while the light is still on")
        if service in READS:
            try:
                answer = await self.hass.services.async_call(domain, name, data, blocking=True, return_response=True)
            except Exception as err:  # noqa: BLE001
                raise Problem(f"{service} didn't work: {err}") from err
            self.values[step["response_variable"]] = answer
            self.read += 1
            return
        ids = data.pop("entity_id", [])
        names = [self.hass.states.get(e).name if self.hass.states.get(e) else e
                 for e in (ids if isinstance(ids, list) else str(ids).split(","))]
        said = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in data.items())
        words = {"turn on": "switch on", "turn off": "switch off"}.get(name.replace("_", " "), name.replace("_", " "))
        self.does.append(f"{words}: {_and(names)}" + (f" ({said})" if said else ""))


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _long(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:g} second{'s' if seconds != 1 else ''}"
    minutes = round(seconds / 60)
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


class SkillMaker:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], ideas: Any, shortcuts: Any,
                 rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self.ideas = ideas
        self.shortcuts = shortcuts
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.learned_skills")
        self.asked: list[str] = []  # when it was asked to learn something, for the daily limit
        self.tried: dict[str, str] = {}  # what it couldn't answer and has already had a go at -> when
        self.working: str | None = None
        self.last: dict[str, Any] = {}
        self._running: dict[str, asyncio.Task[Any]] = {}
        ideas.handle(KIND, self._save_skill, self._remove_skill)
        shortcuts.learned = self

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_LEARN_SKILLS, True))

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.asked = [t for t in data.get("asked") or [] if isinstance(t, str)]
        self.tried = dict(data.get("tried") or {})
        self.last = dict(data.get("last") or {})

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"asked": self.asked, "tried": self.tried, "last": self.last}, 5)

    def forget(self) -> None:
        self.tried, self.last = {}, {}
        self._save()

    def async_stop(self) -> None:
        for task in self._running.values():
            task.cancel()
        self._running.clear()

    def configure(self) -> None:
        """Switched off: nothing new is learned. Skills already learned are the household's, and stay."""
        if not self.enabled:
            self.ideas.drop({KIND})

    def skills(self) -> list[Shortcut]:
        return [s for s in self.shortcuts.items.values() if s.learned]

    def already(self, request: str) -> Shortcut | None:
        """A skill already learned that sounds like this request."""
        # A short name must not swallow extra instructions. Keep quantities, targets,
        # negation and direction, allowing only filler and equivalent number spellings.
        def terms(text: str) -> list[str]:
            words = re.findall(r"\d+(?:\.\d+)?|[^\W\d_]+|%", text.casefold())
            parts = [NUMBER_WORDS.get(w, w) for w in words if w not in SMALL_WORDS]
            # "until off" may precede or follow a duration, but must not jump across targets.
            if (len(parts) >= 3 and parts[-1] == "off" and parts[-2] in ("seconds", "minutes", "hours")
                    and parts[-3].isdigit()):
                parts[-3:] = ["off", parts[-3], parts[-2]]
            return parts

        wanted = terms(request)
        if len(wanted) < 2 or re.search(r"\b(?:no|not|never|without|except|don['’]?t)\b", request, re.I):
            return None
        for item in self.skills():
            for words in (item.name, *item.aliases.split(","), str(item.learned.get("asked") or "")):
                if terms(words) == wanted:
                    return item
        return None

    # ----- checking and trying ----------------------------------------------------------------
    def problems(self, item: Shortcut) -> str | None:
        """Why this skill may not run as the house is now, or None."""
        try:
            checker = Checker(self.hass, self.options, set(item.input_names()))
            checker.check(item.actions)
            if _is_template(item.answer):
                checker.template(item.answer)
            elif item.answer and not checker.changes:
                raise Problem("it changes nothing and its answer is fixed words, so it would say the same whatever "
                              "the house is doing")
        except Problem as err:
            return str(err)
        except Exception as err:  # noqa: BLE001 - an odd shape is a no, never a crash
            return f"its steps don't make sense ({err})"
        return None

    async def async_try(self, item: Shortcut, details: dict[str, Any] | None = None) -> dict[str, Any]:
        """What it would do and say. Raises Problem."""
        if why := self.problems(item):
            raise Problem(why)
        wanted = item.input_names()
        if item.actions:
            from homeassistant.helpers.script import async_validate_actions_config

            try:
                await async_validate_actions_config(self.hass, cv.SCRIPT_SCHEMA(item.actions))
            except Exception as err:  # noqa: BLE001
                raise Problem(f"Home Assistant won't accept the steps: {err}") from err
        trial = Trial(self.hass, {**{k: "10" for k in wanted}, **(details or {})})
        await trial.run(item.actions)
        said = str(trial.render(item.answer)).strip() if item.answer else ""
        if re.search(r"\b(?:unknown|unavailable|None|nan)\b", said):
            raise Problem(f"the answer came out as \"{said[:120]}\", which isn't an answer")
        if not trial.does and not said:
            raise Problem("it wouldn't do or say anything")
        return {"does": trial.does, "says": said, "seconds": trial.seconds}

    # ----- working it out ---------------------------------------------------------------------
    def may_learn(self) -> str | None:
        if not self.enabled:
            return "Learning new skills is switched off (Settings → Mind)"
        if self.working:
            return f"I'm still working out \"{self.working}\""
        day = dt_util.utcnow() - timedelta(days=1)
        self.asked = [t for t in self.asked if (dt_util.parse_datetime(t) or day) > day]
        return f"I've worked on {A_DAY} new skills in the last day, which is my limit" if len(self.asked) >= A_DAY else None

    def _prompt(self, request: str, before: Shortcut | None, wrong: str | None) -> str:
        from .llm_api import _exposed

        words = {w for w in re.findall(r"[a-z]{3,}", request.lower())} - {"the", "and", "for", "when", "what", "how", "can", "you"}
        devices = []
        for st in self.hass.states.async_all():
            if not _exposed(self.hass, st.entity_id) or st.domain in ("person", "device_tracker", "camera", "conversation"):
                continue
            text = f"{st.entity_id} {st.name}".lower()
            close = sum(w in text for w in words)
            more = {k: (v[:15] if isinstance(v, list) else v) for k, v in st.attributes.items()
                    if k in ("unit_of_measurement", "device_class", "state_class", "effect_list", "options", "hvac_modes", "source_list",
                             "min", "max", "temperature", "current_temperature", "supported_color_modes", "preset_modes")}
            devices.append((-close, st.domain not in CHANGES, st.entity_id,
                            f"{st.entity_id} | {st.name} | {str(st.state)[:40]}" + (f" | {json.dumps(more, default=str)}" if more else "")))
        devices.sort()
        shown = devices[:MAX_DEVICES]
        domains = {d[2].split(".", 1)[0] for d in shown}
        actions = []
        for domain, services in sorted(self.hass.services.async_services().items()):
            for name in sorted(services):
                full = f"{domain}.{name}"
                if (domain in CHANGES and domain in domains) or full in READS | ADDS:
                    actions.append(full)
        old = ""
        if before is not None:
            old = ("\nThis skill already exists but has gone wrong. Mend it and keep its name.\n"
                   + json.dumps({"name": before.name, "steps": before.actions, "answer": before.answer}, default=str))
        return (
            "You write one new skill for a smart home, as Home Assistant script steps. Someone asked the house:\n"
            f"\"{request}\"\n{old}\n"
            "Rules:\n"
            "- Use only the devices and actions listed. If they can't do it, set possible to false and say what is missing. "
            "Never pretend, and never swap in a different device for one that isn't there.\n"
            "- Do exactly what was asked and nothing extra.\n"
            "- A step is one of: {\"action\": \"light.turn_on\", \"target\": {\"entity_id\": [\"light.x\"]}, \"data\": {…}}, "
            "{\"delay\": {\"seconds\": 5}}, {\"variables\": {\"name\": \"{{ … }}\"}}, {\"if\": [condition], \"then\": [steps], \"else\": [steps]}, "
            "{\"choose\": [{\"conditions\": […], \"sequence\": […]}], \"default\": […]}, {\"repeat\": {\"count\": 5, \"sequence\": […]}}.\n"
            "- Conditions: state, numeric_state, template, time, sun, and, or, not.\n"
            "- An action that reads (weather.get_forecasts, calendar.get_events, todo.get_items, recorder.get_statistics) needs a "
            "response_variable, which later templates and the answer can use. recorder.get_statistics takes statistic_ids, "
            "start_time, end_time, period (5minute, hour, day, week, month) and types (change, mean, min, max, sum, state).\n"
            "- Templates may use states('x.y'), state_attr, is_state, now(), today_at() and ordinary filters, always with "
            "the device id written out, and always with a default for numbers (| float(0)).\n"
            "- All the waits together: an hour at most.\n"
            f"- For a slow change, such as a fade, never use a transition over {SLOWEST_TRANSITION} seconds. First keep where it "
            "starts in variables, then use a repeat of 20 to 60 small steps with a delay, working out each level from "
            "repeat.index. Put a condition inside the repeat so that it leaves the device alone once someone switches it "
            "off. The answer is said at the start, so say what is happening, not that it's finished.\n"
            "- The answer is spoken aloud in British English: short, with units in words, no symbols. Work out figures in "
            "the template from real readings; never write a figure yourself.\n"
            "- An answer about how something is (open, on, warm) must be worked out by the template from that device's "
            "state, never written as fixed words.\n\n"
            "Devices (id | name | now | more):\n" + "\n".join(d[3] for d in shown)
            + "\n\nActions in this house: " + ", ".join(actions)
            + (f"\n\nYour last try had a problem. Put it right: {wrong}" if wrong else "")
        )

    async def _write(self, request: str, before: Shortcut | None) -> tuple[Shortcut, dict[str, Any], int]:
        from .ai import async_generate

        wrong = None
        for n in range(1, TRIES + 1):
            data = {"task_name": "Sentient: new skill", "instructions": self._prompt(request, before, wrong), "structure": STRUCTURE}
            if entity := self.options.get(CONF_SMART_AI) or self.options.get(CONF_AI_TASK_ENTITY):
                data["entity_id"] = entity
            answer = (await async_generate(self.hass, data, 90)).get("data") or {}
            if not isinstance(answer, dict):
                wrong = "the answer wasn't in the shape asked for"
                continue
            if not answer.get("possible", True):
                raise Problem(str(answer.get("why_not") or "this house hasn't got what it needs")[:300])
            try:
                steps = answer.get("steps") or []
                if isinstance(steps, str):
                    steps = json.loads(re.sub(r"^```(?:json)?|```$", "", steps.strip()).strip() or "[]")
                item = Shortcut(name=(before.name if before else str(answer.get("name") or "").strip()[:60]), actions=steps,
                                aliases=str(answer.get("other_names") or "")[:300], inputs=str(answer.get("details") or "")[:500],
                                answer=str(answer.get("answer") or "")[:1500])
                if not _norm(item.name):
                    raise Problem("it needs a name")
                item.aliases = self._free(item, before)
                return item, await self.async_try(item), n
            except json.JSONDecodeError as err:
                wrong = f"steps wasn't a JSON list ({err})"
            except Problem as err:
                wrong = str(err)
            _LOGGER.debug("A new skill's try %s had a problem: %s", n, wrong)
        raise Problem(f"I tried {TRIES} ways and none passed its checks: the last one because {wrong}")

    def _free(self, item: Shortcut, before: Shortcut | None) -> str:
        """Its other names, without any already taken; its own name must be free."""
        taken = {n for s in self.shortcuts.items.values() if before is None or s.id != before.id for n in s.names()}
        if _norm(item.name) in taken:
            raise Problem(f"there's already a routine called {item.name}: choose another name")
        return ", ".join(a.strip() for a in item.aliases.split(",") if _norm(a) and _norm(a) not in taken)

    def start(self, request: str, *, tell: bool = True) -> dict[str, Any]:
        """Asked to learn something: it's worked out while the conversation carries on."""
        request = " ".join(str(request).split())[:400]
        if why := self.may_learn():
            return {"error": why}
        self.working = request
        self.asked.append(dt_util.utcnow().isoformat())
        self._save()
        self.hass.async_create_background_task(self.async_learn(request, tell=tell), "sentient learning a skill")
        return {"started": True}

    async def async_learn(self, request: str, *, tell: bool = False, mend: Shortcut | None = None,
                          why: str | None = None) -> dict[str, Any]:
        self.working = request
        try:
            item, tried, tries = await self._write(request, mend)
            if not self.enabled:
                return {"error": "switched off"}
            idea = f"skill:{mend.id if mend else _norm(item.name)}"
            does = "; ".join(tried["does"]) or "only answer"
            because = ((why or f"you asked \"{request}\"") + ". In a trial that touched nothing, it would " + does
                       + (f". It would say \"{tried['says']}\"" if tried["says"] else ""))
            if tell:
                self.ideas.declined.pop(idea, None)  # asked for again: an earlier no doesn't stand
            self.ideas.replace(idea, KIND, f"{'Mend' if mend else 'Learn'} \"{item.name}\"", because, {
                "id": mend.id if mend else None, "name": item.name, "actions": item.actions, "aliases": item.aliases,
                "inputs": item.inputs, "answer": item.answer, "asked": request, "seconds": tried["seconds"]})
            result = {"skill": item.name, "does": tried["does"], "says": tried["says"], "tries": tries}
            text = f"I've worked out how to do {item.name}. It's on the Mind page for you to check."
        except Problem as err:
            result = {"error": str(err)}
            text = f"I couldn't work out how to do that: {err}."
        except Exception as err:  # noqa: BLE001 - the AI being away is ordinary
            _LOGGER.debug("Couldn't work out a skill", exc_info=True)
            result = {"error": f"the AI didn't answer ({err})"}
            text = "I couldn't work that out just now, because the AI didn't answer. Ask me again later."
        finally:
            self.working = None
        self.last = {"time": dt_util.utcnow().isoformat(), "asked": request, **{k: result[k] for k in ("skill", "error") if k in result}}
        self._save()
        if (rt := self._rt()) is not None:
            if "error" in result:
                rt.timeline.add("mind", f"Couldn't learn a skill: {request}", result["error"])
            if tell:
                try:
                    await rt.speech.async_say(text, "normal", source="learning")
                except Exception:  # noqa: BLE001 - it's on the Mind page and the timeline either way
                    _LOGGER.debug("Couldn't say how learning went", exc_info=True)
        return result

    # ----- a yes, and a "put that back" -------------------------------------------------------
    async def _save_skill(self, data: dict[str, Any]) -> dict[str, Any]:
        if not self.enabled:
            return {"error": "Learning new skills is switched off"}
        before = self.shortcuts.items.get(data.get("id") or "")
        item = Shortcut(name=data["name"], actions=data["actions"], inputs=data["inputs"], answer=data["answer"])
        if why := self.problems(item):  # the house may have changed since it was worked out
            return {"error": f"It wouldn't work any more: {why}"}
        was = vars(before).copy() if before else None
        made = {"asked": data["asked"], "learned": dt_util.utcnow().isoformat(), "seconds": data["seconds"], "good": 0, "bad": 0,
                "wrong_run": 0, "last_problem": None, "mended": (before.learned or {}).get("mended", 0) + 1 if before and before.learned else 0}
        try:
            saved = self.shortcuts.upsert({**({"id": before.id} if before else {}), "name": data["name"], "actions": data["actions"],
                                           "aliases": data["aliases"], "inputs": data["inputs"], "answer": data["answer"], "learned": made})
        except ValueError as err:
            return {"error": str(err)}
        return {"undo": {"id": saved.id, "was": was}, "note": f"ask for it by name: {saved.name}"}

    async def _remove_skill(self, undo: dict[str, Any]) -> dict[str, Any]:
        if undo.get("was"):
            self.shortcuts.upsert(undo["was"])
            return {"done": True}
        return {"done": True} if self.shortcuts.remove(undo["id"]) else {"error": "That skill has already been deleted"}

    # ----- running ----------------------------------------------------------------------------
    def by_itself(self, item: Shortcut, task: asyncio.Task[Any]) -> None:
        self._running[item.id] = task
        task.add_done_callback(lambda _t: self._running.pop(item.id, None))

    def running(self, item: Shortcut) -> bool:
        return item.id in self._running

    def stop(self, name: str | None = None) -> list[str]:
        stopped = []
        for item_id, task in list(self._running.items()):
            item = self.shortcuts.items.get(item_id)
            if item is not None and (name is None or self.shortcuts.find(name) is item):
                task.cancel()
                stopped.append(item.name)
        return stopped

    def ran(self, item: Shortcut, problem: str | None) -> None:
        """How a run went. Twice wrong in a row and a mended version is worked out."""
        rec = item.learned
        if not rec:
            return
        if problem is None:
            rec["good"], rec["wrong_run"] = rec.get("good", 0) + 1, 0
        else:
            rec["bad"], rec["wrong_run"] = rec.get("bad", 0) + 1, rec.get("wrong_run", 0) + 1
            rec["last_problem"] = problem
            last = dt_util.parse_datetime(rec.get("mend_tried") or "")
            if (rec["wrong_run"] >= WRONG_IN_A_ROW and self.enabled and not self.working
                    and (last is None or dt_util.utcnow() - last > MEND_AGAIN)):
                rec["mend_tried"] = dt_util.utcnow().isoformat()
                self.working = item.name
                self.hass.async_create_background_task(self.async_learn(
                    rec.get("asked") or item.name, mend=item, why=f"it went wrong {rec['wrong_run']} times in a row: {problem}"),
                    "sentient mending a skill")
        self.shortcuts._save()

    # ----- what it couldn't answer ------------------------------------------------------------
    async def async_from_failures(self) -> str | None:
        """Overnight: one thing it was asked this week and couldn't answer. Is there a skill in it?"""
        rt = self._rt()
        reliability = getattr(rt, "reliability", None) if rt is not None else None
        if reliability is None or not self.enabled or self.may_learn():
            return None
        now = dt_util.utcnow()
        self.tried = {k: t for k, t in self.tried.items() if now - (dt_util.parse_datetime(t) or now) < timedelta(days=30)}
        for row in reliability.summary(7).get("recent") or []:
            asked = str(row.get("asked") or "")
            key = _norm(asked)
            if (not any(p.get("kind") == "unanswered" for p in row.get("problems") or []) or len(key.split()) < 3
                    or key in self.tried or self.shortcuts.find(asked)):
                continue
            self.tried[key] = now.isoformat()
            self._save()
            result = await self.async_learn(asked, why=f"you asked \"{asked}\" and I couldn't answer")
            return result.get("skill")
        return None

    def summary(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "working_on": self.working, "last": self.last, "skills": [
            {"name": s.name, "asked": s.learned.get("asked"), "worked": s.learned.get("good", 0), "went_wrong": s.learned.get("bad", 0),
             "last_problem": s.learned.get("last_problem") if s.learned.get("wrong_run") else None} for s in self.skills()]}
