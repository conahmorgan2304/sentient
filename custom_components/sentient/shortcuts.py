"""Named routines: "goodnight", "good morning", "leaving" — a set of actions run on request.

Each routine is a list of ordinary Home Assistant actions (edited with HA's own action
editor on the Settings page), optional checks run first — anything left open, lights
still on — and an optional line to say. Run by voice, from the sidebar page, or with
`sentient.run_routine`. Asked for, so it isn't held back by quiet hours.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import logging
import re
from typing import Any
import uuid

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.helpers.storage import Store

from .own import own_context
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1
OPEN_CLASSES = {"door", "window", "garage_door", "opening"}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


@dataclass
class Shortcut:
    name: str
    actions: list[dict[str, Any]] = field(default_factory=list)
    aliases: str = ""  # other ways of asking, comma separated
    check_open: bool = False
    check_lights: bool = False
    check_locks: bool = False
    say: str = ""
    inputs: str = ""  # details it can be told, one per line: "rooms: which rooms"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:6])
    last_run: str | None = None
    answer: str = ""  # a skill's answer: a template worked out after the steps (learned_skills.py)
    remind: list[str] = field(default_factory=list)  # doors, windows and locks it mentions when they're still open
    taught: dict[str, Any] | None = None  # set on one learned by watching (teach.py), until its steps are edited
    learned: dict[str, Any] | None = None  # set on a skill Sentient built: what was asked, and how its runs have gone

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Shortcut:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

    def input_names(self) -> dict[str, str]:
        out = {}
        for line in (self.inputs or "").splitlines():
            key, _, what = line.partition(":")
            key = re.sub(r"[^a-z0-9_]+", "_", key.strip().lower()).strip("_")
            if key:
                out[key] = what.strip()
        return out

    def names(self) -> list[str]:
        return [_norm(self.name)] + [_norm(a) for a in self.aliases.split(",") if a.strip()]


class Shortcuts:
    verify = None  # () -> bool: check the routine worked (setting "Check routines worked")
    learned: Any = None  # the skill maker: checks a learned skill before each run and keeps count
    taught: Any = None  # the teacher: checks a routine learned by watching before each run
    intents = None  # the action-intent monitor, so motion lights and auto-off give a routine's changes time

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.shortcuts")
        self.items: dict[str, Shortcut] = {}
        self.on_run = None  # set by the runtime: called with a routine's name when it runs

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.items = {}
        for raw in data.get("items", []):
            try:
                item = Shortcut.from_dict(raw)
            except TypeError:
                continue
            self.items[item.id] = item

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"items": [asdict(s) for s in self.items.values()]}, 2)

    def upsert(self, data: dict[str, Any]) -> Shortcut:
        old = self.items.get(data.get("id") or "")
        merged = {**(asdict(old) if old else {}), **data}
        if not _norm(str(merged.get("name") or "")):
            raise ValueError("A routine needs a name")
        if old is None:
            merged.pop("id", None)
        item = Shortcut.from_dict(merged)
        item.name = item.name.strip()
        for existing in self.items.values():
            if existing.id != item.id and set(item.names()) & set(existing.names()):
                raise ValueError(f"There's already a routine called {existing.name} with that name or alias")
        self.items[item.id] = item
        self._save()
        return item

    def remove(self, item_id: str) -> bool:
        if self.items.pop(item_id, None) is None:
            return False
        self._save()
        return True

    def find(self, name: str) -> Shortcut | None:
        if not (want := _norm(name)):
            return None
        if item := self.items.get(name):
            return item
        exact = [item for item in self.items.values() if want in item.names()]
        if exact:
            return exact[0] if len(exact) == 1 else None
        # Match whole words, and only when exactly one routine fits.
        matches = [item for item in self.items.values()
                   if any(n and (f" {n} " in f" {want} " or f" {want} " in f" {n} ")
                          for n in item.names())]
        return matches[0] if len(matches) == 1 else None

    def listing(self) -> list[dict[str, Any]]:
        return [asdict(s) for s in self.items.values()]

    # ----- running ----------------------------------------------------------------
    def checks(self, item: Shortcut, exclude: set[str] | None = None) -> list[str]:
        notes: list[str] = []
        if item.check_open:
            open_now = [
                st.name for st in self.hass.states.async_all("binary_sensor")
                if st.state == "on" and st.attributes.get("device_class") in OPEN_CLASSES
            ]
            if open_now:
                notes.append(_join(open_now) + (" is" if len(open_now) == 1 else " are") + " still open")
        if item.check_locks:
            from .security import check

            unlocked = check(self.hass)["unlocked"]
            if unlocked:
                names = [u["name"] for u in unlocked]
                notes.append(_join(names) + (" is" if len(names) == 1 else " are") + " unlocked")
        if item.remind:
            left = {"binary_sensor": ("on", "still open"), "lock": ("unlocked", "unlocked"), "cover": ("open", "still open")}
            for word in ("still open", "unlocked"):
                names = [st.name for e in item.remind if (st := self.hass.states.get(e)) is not None
                         and left.get(st.domain) == (st.state, word)
                         and not (item.check_locks if st.domain == "lock" else item.check_open and st.domain == "binary_sensor")]
                if names:
                    notes.append(_join(names) + (" is " if len(names) == 1 else " are ") + word)
        if item.check_lights:
            # lights the routine itself switches are reported by its check afterwards, not here
            lit = [st.name for st in self.hass.states.async_all("light") if st.state == "on"
                   and st.entity_id not in (exclude or set())]
            if lit:
                shown = lit[:4] + ([f"{len(lit) - 4} more"] if len(lit) > 4 else [])
                notes.append(_join(shown) + (" is" if len(lit) == 1 else " are") + " still on")
        return notes

    async def async_run(
        self, name: str, context: Context | None = None, details: dict[str, Any] | None = None,
        *, requested_by_person: bool = False,
    ) -> dict[str, Any]:

        item = self.find(name)
        if item is None:
            return {"error": f"No unique routine matching '{name}'; ask for the exact name", "routines": [s.name for s in self.items.values()]}
        wanted = item.input_names()
        variables = {k: None for k in wanted}
        for key, value in (details or {}).items():
            k = re.sub(r"[^a-z0-9_]+", "_", str(key).lower()).strip("_")
            if k in wanted:
                variables[k] = value
        missing = [k for k, v in variables.items() if v in (None, "", [])]
        if missing:
            return {"routine": item.name, "error": "It needs to know: " + "; ".join(f"{k} ({wanted[k]})" for k in missing),
                    "needs": {k: wanted[k] for k in missing}}
        if item.taught and self.taught is not None and (why := self.taught.problems(item.actions)):
            return {"routine": item.name, "error": f"Not run: {why}"}  # the house may have changed since it was learned
        if item.learned and self.learned is not None:
            if self.learned.running(item):
                return {"routine": item.name, "error": f"{item.name} is already going"}
            if why := self.learned.problems(item):  # the house may have changed since it was learned
                self.learned.ran(item, why)
                return {"routine": item.name, "error": f"Not run: {why}"}
            from .learned_skills import QUICK, _long

            if (seconds := float(item.learned.get("seconds") or 0)) > QUICK:
                self.learned.by_itself(item, self.hass.async_create_background_task(
                    self._async_carry_out(item, variables, context, requested_by_person), f"sentient skill {item.name}"))
                return {"routine": item.name, "started": True, "steps": len(item.actions), "notes": [],
                        "said": f"I've started it. It takes about {_long(seconds)}."}
        return await self._async_carry_out(item, variables, context, requested_by_person)

    async def _async_carry_out(self, item: Shortcut, variables: dict[str, Any], context: Context | None,
                               requested_by_person: bool) -> dict[str, Any]:
        from homeassistant.util import dt as dt_util

        from .plans import async_verify, describe, plan

        verify = bool(self.verify()) if self.verify is not None else False
        planned = plan(self.hass, item.actions) if verify else None
        # before the actions, so "still on" means before it ran
        notes = self.checks(item, {s["entity_id"] for s in planned["steps"]} if planned else None)
        from .never import names, touches

        if hit := touches(self.hass, item.actions):
            return {"routine": item.name, "error": f"Not run: it would change {names(self.hass, hit)}, which is on the never-touch list"}
        results: dict[str, Any] = {}
        if item.actions:
            try:
                sequence = await async_validate_actions_config(self.hass, cv.SCRIPT_SCHEMA(item.actions))
                # Registry/group membership and the protected list may change during validation.
                if hit := touches(self.hass, item.actions):
                    return {"routine": item.name, "error": f"Not run: it would change {names(self.hass, hit)}, which is on the never-touch list"}
                script = Script(self.hass, sequence, f"Sentient: {item.name}", DOMAIN, running_description="routine")
                ran = await script.async_run(run_variables=variables, context=context or own_context(self.hass, f"routine: {item.name}"))
                results = dict(getattr(ran, "variables", None) or {})
            except Exception as err:  # noqa: BLE001 - report it, don't crash the caller
                _LOGGER.warning("Routine %s failed: %s", item.name, err)
                if item.learned and self.learned is not None:
                    self.learned.ran(item, str(err))
                return {"routine": item.name, "error": str(err)}
        item.last_run = dt_util.utcnow().isoformat()
        if self.on_run is not None:
            self.on_run(item.name)
        self._save()
        checked = None
        if planned is not None:
            checked = await async_verify(self.hass, planned)
            if self.intents is not None and requested_by_person:
                # Only devices that actually reached a newly requested state get manual-like
                # protection. Scheduled/automatic routines never impersonate a person's request.
                done = set(checked["done"])
                for step in planned["steps"]:
                    action = {"on": "turn_on", "off": "turn_off"}.get(step["expect"])
                    if action and step["entity_id"] in done:
                        self.intents.observe(step["entity_id"], action, "routine")
        said = item.say.strip()
        for k, v in variables.items():
            said = said.replace("{" + k + "}", _join([str(x) for x in v]) if isinstance(v, list) and v else str(v))
        problem = None
        if item.answer:
            from homeassistant.helpers.template import Template

            try:
                said = str(Template(item.answer, self.hass).async_render({**variables, **results}, limited=False)).strip()
            except Exception as err:  # noqa: BLE001 - what it did still stands
                problem = f"its answer couldn't be worked out ({err})"
                said = "I couldn't work out the answer."
        parts = [said] if said else []
        if checked and (missed := describe(self.hass, checked)):
            parts.append(missed)
            problem = problem or missed
        parts += [n[0].upper() + n[1:] + "." for n in notes]
        if item.learned and self.learned is not None:
            self.learned.ran(item, problem)
        result = {"routine": item.name, "steps": len(item.actions), "said": " ".join(parts), "notes": notes}
        if checked is not None:
            result["checked"] = checked
            result["decision"] = {"kind": "routine_plan", "evidence": [
                f"planned:{len(planned['steps'])}", f"done:{len(checked['done'])}",
                f"not_done:{len(checked['not_done'])}", f"not_checked:{checked['unchecked']}",
                f"already_satisfied:{len(checked['already_satisfied'])}",
                *[f"unavailable_before:{e}" for e in planned["unavailable"][:4]]], "ai_used": False}
        return result


async def async_run_actions(hass: HomeAssistant, actions: list[dict[str, Any]], name: str, context: Context | None = None,
                            variables: dict[str, Any] | None = None, before_run=None) -> None:
    """Run a list of ordinary Home Assistant actions (as built in HA's action editor)."""
    if not actions:
        return
    from .never import names, touches

    if hit := touches(hass, actions):
        _LOGGER.warning("Sentient: %s not run — it would change %s, which is on the never-touch list", name, names(hass, hit))
        if before_run is not None:
            raise HomeAssistantError("A target is now on the never-touch list")
        return
    sequence = await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(actions))
    if touches(hass, actions) or (before_run is not None and not before_run()):
        raise HomeAssistantError('Settings or permissions changed before the actions started')
    script = Script(hass, sequence, f"Sentient: {name}", DOMAIN, running_description="actions")
    await script.async_run(run_variables=variables, context=context or own_context(hass, name))


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
