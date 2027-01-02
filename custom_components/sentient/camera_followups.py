"""Short-lived camera selections. Every follow-up checks its own evidence."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
import re

from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from .camera_reply import CAMERA_CHANGED
from .frigate_source import camera_source, origin
from .request_evidence import privacy_stamp
from .voice_id import private_history
from .voice_locale import clean

_PERIOD = r"(?:today|yesterday|in the (?:last|past) (?:[a-z\d]+ hours?|hour))"
_OTHER_TIME = r"(?:earlier(?: today)?|before(?: that)?|last night|this morning|yesterday (?:morning|afternoon|evening))"
_REFERENCE = r"(?:it|them|there|both(?: cameras| of them)?|those cameras|that camera|the same cameras?)"
_REPEAT = re.compile(rf"(?:(?:check|look at) (?P<target>{_REFERENCE})(?: again| (?:right )?now)|what can you see (?:there|on (?:it|them)) now)")
_PERSON = re.compile(rf"(?:was (?:anyone|anybody|someone) (?:there|seen|detected)(?: on {_REFERENCE})?"
                     rf"|did (?:you|they|it) see (?:anyone|anybody|someone)(?: there)?) (?P<period>{_PERIOD}|{_OTHER_TIME})")
_MULTI_PERSON = re.compile(
    rf"was (?:anyone|anybody|someone) (?:seen|detected|spotted) on (?:the )?"
    rf"(?P<names>[\w ,'-]{{1,150}} cameras?) (?P<period>{_PERIOD})[?.!]*", re.I,
)
_PERIOD_ONLY = re.compile(rf"(?:(?:and|what about|how about) )?(?P<period>{_PERIOD}|{_OTHER_TIME})")
_NAMED = re.compile(r"(?:(?:and|what about|how about) (?:the )?)(?P<name>[\w '-]{1,96}?)(?: (?:right )?now)?")
_DESCRIPTION = re.compile(r"what (?:did (?:they|he|she|it) look like|(?:were they|was (?:he|she|it)) (?:wearing|carrying|doing))")
_CAMERAS = "Which device or subject do you mean?"
_TIME = "Which time or occurrence do you mean?"


@dataclass(frozen=True)
class View:
    entity: str
    label: str
    binding: tuple
    spot: str | None
    outline: dict | None


@dataclass(frozen=True)
class Scope:
    views: tuple[View, ...]
    stamp: tuple[int, int]
    options: dict
    request: str
    period: str = ""
    needs_period: bool = False


def _view(hass, rt, entity, label, spot=None):
    entry = entity_registry.async_get(hass).async_get(entity)
    spots = getattr(rt, "spots", None)
    outline = spots.spots.get(spots.find_exact(spot)) if spot and spots is not None else None
    state = hass.states.get(entity)
    binding = (entry.id, entry.unique_id, entry.config_entry_id, entry.disabled_by) if entry else (
        state.name if state and isinstance(state.name, str) else None,
    )
    return View(entity, label, (binding, origin(camera_source(hass, entity))), spot, deepcopy(outline))


def _enabled(options):
    return options.get("conversation_sessions") and options.get("contextual_followups")


def remember(hass, rt, session, views, request, *, period=""):
    """Remember the selection and mode, without observations, facts or permissions."""
    if _enabled(getattr(rt, "options", {})) and not session.closed and not session.forgotten:
        session.camera_scope = Scope(tuple(_view(hass, rt, *view) for view in views),
                                     privacy_stamp(rt), rt.options, request[:300], period)


def _parse(text, scope):
    said = clean(text)
    if match := _REPEAT.fullmatch(said):
        return "live", match["target"]
    if match := _PERSON.fullmatch(said):
        return "history", match["period"]
    if match := _PERIOD_ONLY.fullmatch(said):
        if scope.needs_period or said != match["period"]:
            return "history", match["period"]
    if _DESCRIPTION.fullmatch(said):
        return "description", None
    if match := _NAMED.fullmatch(said):
        return "named", match["name"]
    return None


def continues(text, scope):
    return scope is not None and _parse(text, scope) is not None


def multi_history(text):
    from .clarification import multi_camera_targets

    match = _MULTI_PERSON.fullmatch(" ".join(text.split()))
    if match and (targets := multi_camera_targets("check " + match["names"])):
        return targets, match["period"].lower()
    return None


async def answer(hass, rt, session, incoming, language):
    from .clarification import _camera_names, camera_turn, inspect_cameras, resolve_multi_cameras
    from .llm_api import _entity_read_permission, _exposed
    from .security_voice import (HISTORY_UNVERIFIED, _camera_matches, camera_history_allowed, stated_history_hours,
                                 yesterday_person_reply)

    scope, session.camera_scope = session.camera_scope, None
    if (language or "en").replace("_", "-").split("-")[0].lower() != "en":
        return None
    if explicit := multi_history(incoming.text):
        targets, period = explicit
        rows = resolve_multi_cameras(hass, rt.spots, targets)
        if not rows:
            return {"text": HISTORY_UNVERIFIED}
        scope = Scope(tuple(_view(hass, rt, entity, label) for label, entity in rows),
                      privacy_stamp(rt), rt.options, incoming.text[:300], period)
        follow = "history", period
    elif scope is None or not (follow := _parse(incoming.text, scope)):
        return None

    def current():
        return (rt.options is scope.options and (explicit or _enabled(rt.options))
                and not session.closed and not session.forgotten and privacy_stamp(rt) == scope.stamp
                and not private_history(rt, incoming.device_id, satellite_id=incoming.satellite_id))

    def current_view(view):
        return (hass.states.get(view.entity) is not None
                and view == _view(hass, rt, view.entity, view.label, view.spot))

    if not current():
        return {"text": CAMERA_CHANGED}
    kind, value = follow
    views, period = scope.views, scope.period
    if kind == "description":
        # Selecting a feed or a time span never identifies a particular recorded person or image.
        return {"text": HISTORY_UNVERIFIED}
    if kind == "named":
        names = _camera_names(hass, rt.watches.spots)
        choices = names.get(value) or names.get(value.removesuffix(" camera")) or {}
        if not choices and not value.endswith(" camera"):
            return None  # a different subject still gets its normal route
        if cropped := {key: label for key, label in choices.items() if key[1]}:
            choices = cropped
        elif len(choices) > 1 and value.endswith(" camera"):
            exact = _camera_matches(hass, value, exact_only=True)
            if len(exact) == 1:
                choices = {key: label for key, label in choices.items() if key[0] == exact[0]}
        if len(choices) != 1:
            return {"text": _CAMERAS}
        (entity, spot), label = next(iter(choices.items()))
        views = (_view(hass, rt, entity, label, spot),)
        if clean(incoming.text).endswith(" now"):
            period = ""
    elif kind == "live":
        if ((value in ("it", "that camera", "the same camera") and len(views) != 1)
                or (value and value.startswith("both") and len(views) != 2)):
            session.camera_scope = scope
            return {"text": _CAMERAS}
        period = ""
    elif kind == "history":
        period = value
        if not scope.period and not scope.needs_period and not _PERSON.fullmatch(clean(incoming.text)):
            # A live view has no implied event type for an earlier lookup.
            return {"text": HISTORY_UNVERIFIED}

    readable = await _entity_read_permission(hass, incoming.context)

    def all_views_current():
        return current() and all(current_view(view) and readable(view.entity) and _exposed(hass, view.entity)
                                 for view in views)

    if not all_views_current():
        return {"text": CAMERA_CHANGED}

    if not period:
        if len(views) == 1:
            view = views[0]
            # Preserve a saved crop and its interpretation rules, including the driveway.
            text = scope.request if kind != "named" else "Check " + value
            return await camera_turn(hass, session, rt.watches, text, incoming.context, language,
                                     device_id=incoming.device_id, satellite_id=incoming.satellite_id,
                                     selection=((view.entity, view.spot), view.label),
                                     still_current=all_views_current)
        return await inspect_cameras(hass, session, rt.watches, incoming.text, incoming.context, language,
                                     tuple((view.label, view.entity) for view in views),
                                     incoming.device_id, incoming.satellite_id,
                                     still_current=all_views_current)

    def history_current():
        return (all_views_current()
                and camera_history_allowed(hass, rt, incoming.context, incoming.device_id, incoming.satellite_id))

    if not rt.options.get("instant_answers") or any(view.spot for view in views) or not history_current():
        return {"text": HISTORY_UNVERIFIED}
    if period in ("earlier", "before", "before that"):
        session.camera_scope = replace(scope, views=views, needs_period=True)
        session.question = _TIME
        session.listen_reason = "follow_up_clarification"
        return {"text": _TIME, "listen": True}
    if period not in ("today", "yesterday") and not 1 <= (stated_history_hours(period) or 0) <= 168:
        return {"text": HISTORY_UNVERIFIED}
    now = dt_util.now()
    replies = []
    for view in views:
        question = f"Was anyone seen on {view.entity} {period}?"
        replies.append(await yesterday_person_reply(hass, rt, replace(incoming, text=question), history_current,
                                                     checked_at=now, retain_scope=False))
    readable = await _entity_read_permission(hass, incoming.context)
    if not history_current():
        return {"text": HISTORY_UNVERIFIED}
    if _enabled(rt.options):
        session.camera_scope = replace(scope, views=views, period=period, needs_period=False)
    session.entities = [view.entity for view in views]
    session.task_state = "completed"
    session.command_turn = True
    session.question = ""
    if len(replies) > 1:
        return {"text": " ".join(f"{view.label}: {reply}" for view, reply in zip(views, replies, strict=True))}
    return {"text": replies[0]}
