"""Carrying out a few device actions safely, for watches that act and plans.

The same checks as rules, plus one more: every device must be exposed to voice assistants (so Sentient only
touches what the house already lets the voice control). Steps are built from what the voice said
("turn off" + "hall light"), checked, carried out as ordinary Home Assistant actions, and then each one is read
back from the device itself so the answer can say what didn't happen.

Never: alarms, locks, scripts, scenes, templates, device actions, or anything on the never-touch list.

What it says is never stronger than the evidence, one clause per device: "I've turned off …" only when the change
carries Sentient's own context; "… is now off" when it got there with nothing linking it to the request; "… was
already reporting off" (no command sent); "… but something else changed it too" when a person or an automation
also did; "… switched off, but it's on now" when it changed back; "I sent the request, but couldn't confirm …"
when nothing reported; "… is still on" when it reported something else; failed and not-attempted steps by name.
Nothing is retried or replayed.
"""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

MAX_STEPS = 12
STEP_KEYS = ("brightness_pct", "temperature")


def exposed(hass: HomeAssistant, entity_id: str) -> bool:
    try:
        from homeassistant.components.homeassistant.exposed_entities import async_should_expose
    except ImportError:  # pragma: no cover - very old Home Assistant
        return True
    return bool(async_should_expose(hass, "conversation", entity_id))


BARE_ACTIONS = {"turn_on", "turn_off", "toggle"}


def build(hass: HomeAssistant, steps: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
    """Spoken steps -> Home Assistant actions, or the reason they can't be used (for the voice to say)."""
    from .never import blocked
    from .rules import safe_actions
    from .watches import resolve_entity

    if not steps:
        return [], "say what to do"
    if len(steps) > MAX_STEPS:
        return [], f"that's more than {MAX_STEPS} steps; split it up"
    actions: list[dict[str, Any]] = []
    for step in steps:
        service = str(step.get("action") or "").strip()
        if "." not in service:
            # the voice often says just "turn_off": the device named says which kind of thing it is
            named = resolve_entity(hass, str(step.get("target") or "")) if service in BARE_ACTIONS else None
            if named is None:
                return [], f"'{service}' isn't an action like light.turn_off"
            service = f"{named.split('.', 1)[0]}.{service}"
        domain = service.split(".", 1)[0]
        target = resolve_entity(hass, str(step.get("target") or ""), domain) or resolve_entity(hass, str(step.get("target") or ""))
        if target is None:
            return [], f"I can't find '{step.get('target')}' — ask which device they mean"
        if not exposed(hass, target):
            name = getattr(hass.states.get(target), "name", target)
            return [], f"{name} isn't one the voice is allowed to control"
        if blocked(hass, target):
            name = getattr(hass.states.get(target), "name", target)
            return [], f"{name} is on the never-touch list"
        data = {k: step[k] for k in STEP_KEYS if step.get(k) is not None}
        actions.append({"action": service, "target": {"entity_id": target}, **({"data": data} if data else {})})
    if why := safe_actions(actions):
        return [], why
    return actions, None


_OPENING = {"door", "window", "garage_door", "opening", "gate"}


def thing(hass: HomeAssistant, entity_ref: str) -> str:
    """'the back door' for whatever was named (an entity id or the words used)."""
    from .watches import resolve_entity

    entity_id = entity_ref if "." in entity_ref and hass.states.get(entity_ref) else resolve_entity(hass, entity_ref)
    state = hass.states.get(entity_id) if entity_id else None
    return f"the {(state.name if state is not None else entity_ref).lower()}"


def state_phrase(hass: HomeAssistant, entity_ref: str, value: str) -> str:
    """'open' rather than 'on' for a door; otherwise the state as said."""
    from .watches import resolve_entity

    entity_id = entity_ref if "." in entity_ref and hass.states.get(entity_ref) else resolve_entity(hass, entity_ref)
    state = hass.states.get(entity_id) if entity_id else None
    if state is not None and state.attributes.get("device_class") in _OPENING:
        return {"on": "open", "off": "closed"}.get(value, value)
    return value


def words(hass: HomeAssistant, actions: list[dict[str, Any]], past: bool = False) -> str:
    """'turn off the hall light and turn on the kitchen light at 30%' (or 'turned off …' when past)."""
    parts = []
    for a in actions:
        service = str(a.get("action") or "")
        verb = service.split(".", 1)[-1].replace("_", " ")
        if past:
            verb = {"turn on": "turned on", "turn off": "turned off", "toggle": "toggled", "start": "started",
                    "stop": "stopped", "return to base": "sent back", "set temperature": "set",
                    "open cover": "opened", "close cover": "closed", "media pause": "paused",
                    "select option": "set", "set value": "set", "press": "pressed"}.get(verb, verb)
        else:
            verb = {"set temperature": "set", "open cover": "open", "close cover": "close", "return to base": "send back",
                    "media pause": "pause", "select option": "set", "set value": "set"}.get(verb, verb)
        target = (a.get("target") or {}).get("entity_id")
        state = hass.states.get(target) if isinstance(target, str) else None
        name = (state.name if state is not None else str(target)).lower()
        data = a.get("data") or {}
        extra = f" at {data['brightness_pct']}%" if "brightness_pct" in data else (
            f" to {data['temperature']}°" if "temperature" in data else "")
        if verb == "send back":
            parts.append(f"send the {name} back{extra}")
        else:
            parts.append(f"{verb} the {name}{extra}")
    if not parts:
        return ""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


SETTLE_SECONDS = 2.0  # after every device reports, watch a moment longer for a change back


def _name(hass: HomeAssistant, entity_id: str) -> str:
    st = hass.states.get(entity_id)
    return f"the {(st.name if st is not None else entity_id).lower()}"


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _clause(hass: HomeAssistant, step: dict[str, Any]) -> str:
    """One sentence per device, never claiming more than the evidence shows (see the module notes)."""
    name, want, status = _name(hass, step["entity_id"]), step.get("expect"), step["status"]
    now = str(step.get("now") or "").replace("_", " ")
    return {
        "ours": f"I've {step['phrase_past']}.",
        "now": f"{_cap(name)} is now {want}.",
        "already": f"{_cap(name)} was already reporting {want}.",
        "competing": f"{_cap(name)} is {want}, but something else changed it too, so I can't tell which request did it.",
        "back": f"{_cap(name)} switched {want}, but it's {now} now.",
        "unconfirmed": f"I sent the request, but couldn't confirm {name} turned {want}." if want in ("on", "off")
        else f"I sent the request, but couldn't confirm {name} is {want}.",
        "still": f"{_cap(name)} is still {now}.",
        "failed": f"I tried to {step['phrase']}, but it didn't work.",
        "not_attempted": f"I didn't try to {step['phrase']}, because an earlier step didn't work.",
        "unchecked": f"I sent the request to {step['phrase']}, but can't check it.",
    }[status]


async def async_carry_out(hass: HomeAssistant, actions: list[dict[str, Any]], name: str,
                          verify_seconds: float | None = None, *, before_run=None) -> dict[str, Any]:
    """Run the actions under Sentient's own context, then say what each device shows — and only claim what the
    evidence supports. Returns {'said', 'not_done', 'done', 'already_satisfied', 'steps'}."""
    import asyncio

    from homeassistant.const import EVENT_STATE_CHANGED

    from .never import touches
    from .own import own_context
    from .plans import DEAD, VERIFY_SECONDS, _reached, _targets, plan
    from .rules import safe_actions
    from .shortcuts import async_run_actions

    if why := safe_actions(actions):
        return {"said": f"I didn't do it: {why}.", "not_done": actions, "done": [], "error": why}
    if touches(hass, actions):
        return {"said": "I didn't do it: one of those devices is on the never-touch list.", "not_done": actions,
                "done": [], "error": "never-touch"}
    def targets_exposed():
        for a in actions:
            target = (a.get("target") or {}).get("entity_id") or (a.get("data") or {}).get("entity_id")
            targets = [target] if isinstance(target, str) else target or []
            if any(not isinstance(eid, str) or not exposed(hass, eid) for eid in targets):
                return False
        return True

    if not targets_exposed():
        return {"said": "I didn't do it: one of those devices is no longer one the voice can control.",
                "not_done": actions, "done": [], "error": "not exposed"}
    flat = all(isinstance(a, dict) and isinstance(a.get("action") or a.get("service"), str) for a in actions)
    groups = [[a] for a in actions] if flat else [list(actions)]  # one step per action; anything else runs whole
    context = own_context(hass, name)
    steps: list[dict[str, Any]] = []
    sends: list[tuple[list[dict[str, Any]], list[dict[str, Any]]]] = []
    for group in groups:
        planned = plan(hass, group)
        mine = []
        phrase, phrase_past = words(hass, group), words(hass, group, past=True)
        data = (group[0].get("data") or {}) if len(group) == 1 else {}
        for p in planned.get("steps") or []:
            at_target = _reached(p.get("before"), p["expect"]) and not planned.get("conditional")
            # at its target already: nothing to send, unless a level or temperature was asked for, which the
            # on/off state can't show, so that is sent and reported as not checked
            status = ("unchecked_pending" if data else "already") if at_target else "pending"
            mine.append({"entity_id": p["entity_id"], "expect": p["expect"], "phrase": phrase,
                         "phrase_past": phrase_past, "status": status})
        if not planned.get("steps") or planned.get("unchecked") or planned.get("conditional"):
            for eid in [e for a in group for e in _targets(a)] or ["?"]:
                if not any(m["entity_id"] == eid for m in mine):
                    mine.append({"entity_id": eid, "expect": None, "phrase": phrase, "phrase_past": phrase_past,
                                 "status": "unchecked_pending"})
        steps += mine
        if any(m["status"] != "already" for m in mine) or not mine:
            sends.append((group, mine))
        # nothing to send for a device already where it was asked to be: no command at all

    seen: dict[str, list[tuple[str, Any]]] = {}
    wanted = {s["entity_id"] for s in steps}

    def _changed(event) -> None:
        eid = event.data.get("entity_id")
        new = event.data.get("new_state")
        if eid in wanted and new is not None:
            seen.setdefault(eid, []).append((new.state, new.context))

    unsub = hass.bus.async_listen(EVENT_STATE_CHANGED, _changed)
    error = None
    try:
        failed = False
        for group, mine in sends:
            if failed:
                for m in mine:
                    if m["status"] != "already":
                        m["status"] = "not_attempted"
                continue
            try:
                await async_run_actions(hass, group, name, context=context, before_run=lambda: (
                    (before_run is None or before_run()) and not touches(hass, actions) and targets_exposed()))
            except Exception as err:  # noqa: BLE001 - a failed device is reported, not raised
                failed, error = True, type(err).__name__
                for m in mine:
                    if m["status"] != "already":
                        m["failed"] = True
        # wait for the devices, then a moment longer to see whether anything changes straight back
        checking = [s for s in steps if s["status"] == "pending" and not s.get("failed")]
        seconds = VERIFY_SECONDS if verify_seconds is None else verify_seconds
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        while checking and loop.time() < deadline:
            if all(_reached(getattr(hass.states.get(s["entity_id"]), "state", None), s["expect"]) for s in checking):
                await asyncio.sleep(min(SETTLE_SECONDS, max(0.0, deadline - loop.time())))
                break
            await asyncio.sleep(0.5)
    finally:
        unsub()

    def ours(ctx) -> bool:
        return ctx is not None and (ctx.id == context.id or ctx.parent_id == context.id)

    def competing(ctx) -> bool:
        return ctx is not None and not ours(ctx) and bool(ctx.user_id or ctx.parent_id)

    for s in steps:
        status = s["status"]
        if status == "unchecked_pending":
            s["status"] = "failed" if s.get("failed") else "unchecked"
            continue
        if status != "pending":
            continue
        now = getattr(hass.states.get(s["entity_id"]), "state", None)
        s["now"] = now
        history = seen.get(s["entity_id"], [])
        reached_by = [ctx for state, ctx in history if _reached(state, s["expect"])]
        if _reached(now, s["expect"]):
            if any(ours(c) for c in reached_by) and any(competing(c) for c in reached_by):
                s["status"] = "competing"
            elif any(ours(c) for c in reached_by):
                s["status"] = "ours"
            else:
                s["status"] = "now"  # it got there, but nothing shows the request did it
        elif s.get("failed"):
            s["status"] = "failed"
        elif reached_by:
            s["status"] = "back"
        elif now in DEAD or now is None or not history:
            s["status"] = "unconfirmed"
        else:
            s["status"] = "still"
    good = ("ours", "now", "already", "competing")
    clauses = list(dict.fromkeys(_clause(hass, s) for s in steps))  # one action on several devices: said once
    said = " ".join(clauses[:6]) + (f" And {len(clauses) - 6} more." if len(clauses) > 6 else "")
    if not steps:
        said = f"I tried to {words(hass, actions)}, but it didn't work." if error else f"I sent the request to {words(hass, actions)}."
    return {
        "said": said,
        "done": [s["entity_id"] for s in steps if s["status"] in ("ours", "now", "competing")],
        "already_satisfied": [s["entity_id"] for s in steps if s["status"] == "already"],
        "not_done": [{"entity_id": s["entity_id"], "expect": s.get("expect"), "now": s.get("now"), "status": s["status"]}
                     for s in steps if s["status"] not in good + ("unchecked",)]
        + ([] if steps or not error else list(actions)),
        "steps": [{k: s.get(k) for k in ("entity_id", "expect", "now", "status")} for s in steps],
        **({"error": error} if error else {}),
    }
