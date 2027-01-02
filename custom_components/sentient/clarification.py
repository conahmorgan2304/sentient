"""Bounded device/value clarification. A selection is data, never action approval."""
from __future__ import annotations

import logging
import re
from copy import deepcopy
from difflib import SequenceMatcher

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.helpers import area_registry as ar

from .presence import area_of
from .voice_locale import clean

_LOGGER = logging.getLogger(__name__)

CONF = 'specific_clarification'
# A rejected list is not a smaller list of choices. In guarded Assist it
# terminates this request; only a fresh, explicit request can start another.
UNRESOLVED_DEVICE = 'unresolved_device'
DEVICE_NAME_QUESTION = 'Which device do you mean? Please repeat the full request with its name.'

# Deliberately accept only short, read-only inspection commands here. More
# complex requests, including historical and cross-system questions, use Assist.
_CAMERA_REQUESTS = {
    'en': (r"(?:please )?(?:(?:can|could) you (?:please )?)?(?:check|look at) (?:the )?(.+?)(?: (?:right )?now)?", "Did you mean {name}?"),
    'fr': (r"(?:vérifie|regarde) (?:(?:le|la|les) |l')?(.+)", "Tu voulais dire {name} ?"),
    'fi': (r"(?:tarkista|katso) (.+)", "Tarkoititko kohdetta {name}?"),
}


def _camera_request(text, language):
    code = (language or 'en').replace('_', '-').split('-')[0].lower()
    pattern, question = _CAMERA_REQUESTS.get(code, ('', ''))
    said = clean(text)
    match = re.fullmatch(pattern, said)
    if match:
        return match[1], question
    if code == "en" and re.fullmatch(
            r"how many (?:cars|vans|vehicles) (?:are|can you see) (?:parked )?(?:on|in) (?:the |my |our )?drive(?:way)?(?: (?:right )?now)?", said):
        return "drive", question
    return None, None


def rabbit_spot(spots):
    """Only a unique explicitly drawn rabbit/hutch location; no whole-garden fallback."""
    if spots is None:
        return None
    matches = [spot for spot in spots.listing()
               if any(re.search(r"\b(?:rabbits?|hutch)\b", clean(label))
                      for label in (spot["name"], *spot["also_called"].split(",")))]
    return matches[0] if len(matches) == 1 else None


def rabbit_now(text):
    said = clean(text)
    return bool(re.fullmatch(
        r"(?:can you see|can you spot|are there|check on|check|look at) (?:the |our |my )?rabbits?"
        r"(?: (?:in|at|inside) (?:their |the )?(?:rabbit )?(?:pen|hutch))?(?: (?:right )?now)?", said))


def rabbit_history(text):
    said = clean(text)
    return bool(re.fullmatch(
        r"(?:how have (?:the |our |my )?rabbits? been|have (?:the |our |my )?rabbits? been (?:active|visible)"
        r"|(?:have you|did you) (?:see|seen|spot|spotted) (?:the |our |my )?rabbits?)"
        r" (?:today|yesterday|since yesterday)", said))


def _camera_names(hass, spots):
    """Exact names and registry aliases. Keep collisions visible to the caller."""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    names = {}
    for state in hass.states.async_all('camera'):
        entry = registry.async_get(state.entity_id)
        area = ar.async_get(hass).async_get_area(area_of(hass, state.entity_id) or '')
        labels = [state.name, state.entity_id, *(entry.aliases if entry else ())]
        if isinstance(state.name, str) and not clean(state.name).endswith(" camera"):
            labels.append(state.name + " camera")
        if area:
            labels.extend([area.name, *area.aliases])
        for label in labels:
            # HA can expose a non-text placeholder for a computed friendly name.
            if isinstance(label, str) and (name := clean(label)):
                names.setdefault(name, {})[(state.entity_id, None)] = label
    if spots is not None:
        for spot in spots.listing():
            for label in [spot['name'], *spot['also_called'].split(',')]:
                if label.strip():
                    name = clean(label)
                    for key in {name, name.removeprefix("the ")}:
                        if key:
                            names.setdefault(key, {})[(spot['camera'], spot['name'])] = spot['name']
    return names


def multi_camera_targets(text):
    """A complete, bounded English live inspection; never a history or mixed action request."""
    match = re.fullmatch(
        r"\s*(?:please )?(?:(?:can|could) you (?:please )?)?(?:check|look at) (?:the )?"
        r"([\w ,'-]{1,150} cameras?)(?: (?:right )?now)?"
        r"(?:[,.!? ]+tell me what you (?:can )?see)?[.!? ]*",
        text, re.I,
    )
    if not match:
        return ()
    parts = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", match[1], flags=re.I)
    if not 2 <= len(parts) <= 4:
        return ()
    return tuple(clean(part).removeprefix("the ").removesuffix(" cameras").removesuffix(" camera")
                 for part in parts)


def resolve_multi_cameras(hass, spots, targets):
    from .security_voice import _camera_matches

    # No fuzzy matching, no implicit extra view, and no widening a drawn spot.
    selected = []
    for target in targets:
        if (target in ("drive", "driveway") or (spots is not None and
                (spots.find_exact(target) or spots.find_exact(target + " camera")))):
            return ()
        matches = _camera_matches(hass, target + " camera", exact_only=True)
        if len(matches) != 1 or matches[0] in {eid for _, eid in selected}:
            return ()
        selected.append((f"{target.capitalize()} camera", matches[0]))
    return tuple(selected)


async def inspect_cameras(hass, session, watches, text, context, language, rows, device_id, satellite_id,
                          *, still_current=lambda: True):
    from . import phrases
    from .camera_followups import remember
    from .camera_reply import CameraCheck
    from .llm_api import _entity_read_permission, _exposed
    from .request_evidence import privacy_stamp
    from .voice_id import private_history
    from .voice_timing import measure

    rt = getattr(watches, "runtime", None)
    stamp = privacy_stamp(rt)
    readable = await _entity_read_permission(hass, context)

    def allowed():
        return (still_current() and not session.closed and not session.forgotten and privacy_stamp(rt) == stamp
                and not private_history(rt, device_id, satellite_id=satellite_id))

    def can_look(eid):
        return readable(eid) and _exposed(hass, eid)

    session.pending = None
    session.question = ''
    session.command_turn = True
    session.listen_reason = 'camera_inspection'
    session.goal = text[:200]
    session.entities = []
    checks = []
    for label, eid in rows:
        receipt = CameraCheck()
        # The label is derived from the request, not a possibly private registry name.
        checks.append((label, eid, receipt))
        if not (allowed() and can_look(eid) and await candidates(hass, [eid], context)):
            continue
        session.entities.append(eid)
        try:
            with measure("camera_read"):
                await watches.async_look(eid, "Describe only what is visible in this camera right now. "
                                         "Do not infer anyone's identity, ownership or activity outside the image.",
                                         target_entity=eid, fresh=True, receipt=receipt,
                                         allowed=allowed, readable=can_look)
        except Exception:  # noqa: BLE001 - speak only the receipt; never infer a reason for failure
            _LOGGER.debug("Could not complete a requested camera inspection", exc_info=True)
    await phrases.async_load(hass, language)
    replies = []
    access = [bool(await candidates(hass, [eid], context)) for _, eid in rows]
    for (label, eid, receipt), shared in zip(checks, access, strict=True):
        usable = shared and allowed() and can_look(eid) and receipt.usable()
        replies.append(f"{label}: {receipt.text(disclose=usable, language=language)}")
    if all(access) and allowed() and all(can_look(eid) and receipt.usable() for _, eid, receipt in checks):
        remember(hass, rt, session, [(eid, label) for label, eid in rows], text)
    session.task_state = 'completed'
    return {"text": " ".join(replies)}


async def camera_turn(hass, session, watches, text, context, language, *, affirmative=False, device_id=None,
                      satellite_id=None, selection=None, still_current=lambda: True):
    """Resolve exact inspections and offer a single likely transcription correction."""
    item = session.clarification
    prior = session.camera_topic
    session.camera_topic = None
    target, template = _camera_request(text, language)
    if not selection and not item and (language or "en").split("-")[0] == "en" and (targets := multi_camera_targets(text)):
        # Preserve a literal camera name which itself contains "and".
        singular = _camera_names(hass, watches.spots).get(target, {})
        if not singular:
            rows = resolve_multi_cameras(hass, watches.spots, targets)
            if not rows:
                return {"text": "Which camera do you mean?", "listen": True}
            return await inspect_cameras(hass, session, watches, text, context, language, rows,
                                         device_id, satellite_id)
    if item and item['kind'] == 'camera':
        session.clarification = None
        session.question = session.missing_detail = ''
        if affirmative or clean(text) == clean(item['name']):
            # A read-only selection may use yes. It must never reach an action confirmation.
            target = item['target']
        else:
            item = None
    else:
        item = None
    rabbit = rabbit_now(text) if (language or "en").split("-")[0] == "en" else False
    if rabbit and (drawn := rabbit_spot(watches.spots)):
        target = clean(drawn["name"]).removeprefix("the ")
    elif rabbit:
        from .request_evidence import CROP_FAILED

        return {"text": CROP_FAILED}
    if not target and not selection:
        return None
    names = _camera_names(hass, watches.spots)
    choices = {selection[0]: selection[1]} if selection else names.get(target, {})
    if item:
        choices = {key: name for key, name in choices.items() if key == item['camera']}
        if len(choices) != 1:
            return {'text': 'That camera or spot is no longer available.'}
    if not selection and target in ("drive", "driveway"):
        # An exact driveway request needs an outline; a camera called Drive is not a substitute.
        rt = getattr(watches, "runtime", None)
        drive = getattr(rt, "drive", None)
        if drive is not None and (saved := drive.spot()) is not None:
            choices = {(saved["camera"], saved["name"]): saved["name"]}
        elif not any(spot for _, spot in choices):
            from .request_evidence import CROP_FAILED, log_drive, privacy_stamp
            from .voice_id import private_history

            if rt is not None and not private_history(rt, device_id):
                log_drive(rt, CROP_FAILED, privacy_stamp(rt))
            return {"text": CROP_FAILED}
    # The configured doorbell is a deliberate choice for this exact role,
    # not permission to resolve any other shared alias by guessing.
    if target == "doorbell" and len(choices) > 1:
        rt = getattr(watches, "runtime", None)
        configured = getattr(rt, "options", {}).get("door_camera")
        exact = {(eid, spot): label for (eid, spot), label in choices.items()
                 if eid == configured and not spot and (state := hass.states.get(eid))
                 and isinstance(state.name, str) and "doorbell" in clean(state.name).split()}
        if exact:
            choices = exact
    if not choices and prior and target:
        old_target, camera, label = prior
        # A known subject is never a transcription correction. Require a close
        # spelling match with the same initial and bounded length.
        known = any(clean(label) == target
                    for state in hass.states.async_all()
                    for label in (state.name, state.entity_id) if isinstance(label, str))
        known = known or any(target in {clean(area.name), *(clean(a) for a in area.aliases)}
                             for area in ar.async_get(hass).async_list_areas())
        similar = (4 <= len(target) <= 30 and target[0] == old_target[0]
                   and abs(len(target) - len(old_target)) <= 1
                   and SequenceMatcher(None, old_target, target, autojunk=False).ratio() >= 2 / 3)
        if (not known and similar and camera in names.get(old_target, {})
                and (readable := await candidates(hass, [camera[0]], context))
                and not session.closed and not session.forgotten):
            question = template.format(name=label)
            session.pending = None
            session.clarification = {'kind': 'camera', 'request': text[:300], 'target': old_target,
                                     'camera': camera, 'name': label, 'choices': readable, 'question': question}
            session.question = question
            session.task_state = 'waiting'
            session.missing_detail = 'camera'
            session.listen_reason = 'specific_clarification'
            return {'text': question, 'listen': True}
    cropped = {key: label for key, label in choices.items() if key[1]}
    choices = cropped or choices  # same name can denote a camera and its configured crop
    if not cropped and len(choices) > 1 and target.endswith(" camera"):
        # Explicit primary name beats an alias assigned to another feed.
        from .security_voice import _camera_matches

        exact = _camera_matches(hass, target, exact_only=True)
        if len(exact) == 1:
            choices = {key: label for key, label in choices.items() if key[0] == exact[0]}
    if len(choices) != 1:
        if choices and all(not spot for _, spot in choices):
            return {"text": "Which camera do you mean?", "listen": True}
        return None
    (entity_id, spot), label = next(iter(choices.items()))
    if not await candidates(hass, [entity_id], context):
        return {'text': 'That camera is not available to this conversation.'} if item else None
    if session.closed or session.forgotten:
        return {'text': 'That conversation has ended. Please start again.'}
    session.pending = None
    session.question = ''
    session.command_turn = True
    session.listen_reason = 'camera_inspection'
    session.goal = (item['request'] if item else text)[:200]
    session.entities = [entity_id]
    from . import phrases
    from .camera_reply import CameraCheck
    from .language import language_name
    from .llm_api import _entity_read_permission, _exposed
    from .voice_timing import measure
    from .request_evidence import privacy_stamp, remember
    from .voice_id import private_history

    rt = getattr(watches, "runtime", None)
    stamp = privacy_stamp(rt)
    receipt = CameraCheck()

    def allowed():
        return (still_current() and not session.closed and not session.forgotten
                and privacy_stamp(rt) == stamp and not private_history(rt, device_id, satellite_id=satellite_id))

    readable = await _entity_read_permission(hass, context)
    try:
        with measure("camera_read"):
            await watches.async_look(
                entity_id, (f"{text} Describe only what is visible in the saved rabbit area. "
                            "If the rabbits aren't visible, say that; never infer their absence or health."
                            if rabbit else text if target in ("drive", "driveway")
                            else f"What is visible in this image? Reply in {language_name(language)}."),
                spot, target_entity=entity_id, fresh=True, receipt=receipt, allowed=allowed,
                readable=lambda eid: readable(eid) and _exposed(hass, eid),
            )
    except Exception:  # noqa: BLE001 - the receipt says exactly how far the check got
        pass
    await phrases.async_load(hass, language)
    access = await candidates(hass, [entity_id], context)
    usable = bool(access and allowed() and receipt.usable())
    if rt is not None and usable:
        remember(rt, device_id, "drive" if target in ("drive", "driveway") else "camera",
                 receipt.proof, (entity_id,), stamp)
    session.task_state = 'completed'
    if usable:
        from .camera_followups import remember as remember_scope

        remember_scope(hass, rt, session, [(entity_id, label, spot)], text)
    if target and usable and receipt.answer:
        session.camera_topic = (target, (entity_id, spot), label)
    return {'text': receipt.text(disclose=usable, language=language)}



# A narrow, explicit light-power request. "Kill the light in the air" does
# not mean "in here": an unknown qualifier is never converted to a room.
_ROOM_KILL = re.compile(r"kill (?:the )?lights? in (?P<room>[\w][\w '-]{0,79})")
_HERE_POWER = (
    re.compile(r"(?:turn|switch) (?P<power>on|off) (?:the )?lights? in here"),
    re.compile(r"(?:turn|switch) (?:the )?lights? in here (?P<power>on|off)"),
    re.compile(r"(?:turn|switch) (?:the )?lights? (?P<power>on|off) in here"),
)


def room_light_request(text):
    """Return (power, qualifier) only for a complete English room-light command."""
    from .local_commands import plainly

    said = clean(plainly(text))
    if match := _ROOM_KILL.fullmatch(said):
        return "off", match["room"]
    if match := next((m for pattern in _HERE_POWER if (m := pattern.fullmatch(said))), None):
        return match["power"], "here"
    return None


def room_light_ids(hass, device_id):
    """Only exposed, physical light entities in the speaking device's exact area.

    Do not select a light group (it might operate lights in other rooms) or
    choose by state, similarity, or proximity.
    """
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    device = dr.async_get(hass).async_get(device_id) if device_id else None
    area_id = device.area_id if device else None
    if not area_id or ar.async_get(hass).async_get_area(area_id) is None:
        return []
    registry = er.async_get(hass)
    return sorted(state.entity_id for state in hass.states.async_all("light")
                  if area_of(hass, state.entity_id) == area_id
                  and async_should_expose(hass, "conversation", state.entity_id)
                  and (entry := registry.async_get(state.entity_id)) is not None
                  and entry.platform != "group" and "entity_id" not in state.attributes)


def hold_unresolved_device(session):
    """A refusal marker, not a target/value selection or a resumable task."""
    session.pending = session.clarification_resolution = None
    session.entities.clear()
    session.goal = session.topic = ''
    session.correction = session.follow_up_context = session.working_context = None
    session.resume_context = session.request_evidence = None
    session.active = False
    session.task_state = 'waiting'
    session.question = DEVICE_NAME_QUESTION
    session.listen_reason = 'specific_clarification'
    session.clarification = {'kind': UNRESOLVED_DEVICE, 'question': DEVICE_NAME_QUESTION, 'turn': session.turn}


def enabled(options):
    return bool(options.get(CONF) and options.get('conversation_sessions'))


async def candidates(hass, ids, context):
    user_id = getattr(context, 'user_id', None)
    user = await hass.auth.async_get_user(user_id) if user_id else None
    if user_id and (user is None or not user.is_active):
        return []
    rows = []
    for eid in dict.fromkeys(ids):
        state = hass.states.get(eid)
        if state is None or not async_should_expose(hass, 'conversation', eid):
            continue
        if user and not user.permissions.check_entity(eid, POLICY_READ):
            continue
        area = ar.async_get(hass).async_get_area(area_of(hass, eid) or '')
        name, room = state.name, area.name if area else ''
        label = f'{name} ({room})' if room else name
        rows.append({'entity_id': eid, 'name': name, 'area': room, 'label': label})
    return rows


async def offer(hass, session, ids, context, kind='device'):
    """Ask for a missing device name, a choice between real devices, or a temperature."""
    if session.closed or session.forgotten or not session.running:
        return {'error': 'No active conversation'}
    if session.owner[2] != getattr(context, 'user_id', None):
        return {'error': 'This clarification belongs to a different user'}
    turn = session.turn
    if (session.clarification or {}).get('kind') == UNRESOLVED_DEVICE:
        return {'error': 'The device choices were not resolved. Wait for a fresh request.'}
    if kind not in ('device', 'temperature'):
        return {'error': 'Unsupported clarification kind'}
    resolution = session.clarification_resolution or {}
    if (kind == 'temperature' and 'temperature' in resolution) or (kind == 'device' and resolution.get('entities')):
        return {'error': 'The user already supplied this detail. Use clarification_resolution; do not ask the same question again.'}
    if kind == 'device':
        if not ids:
            return {'question': 'Which device do you mean?', 'choices': [],
                    'note': 'Ask for the device name and wait. Do not guess or act.'}
        if not 2 <= len(ids) <= 5 or len(set(ids)) != len(ids):
            return {'error': 'Provide two to five distinct candidate entity IDs; narrow the choices first'}
        rows = await candidates(hass, ids, context)
        if (session.closed or session.forgotten or not session.running or session.turn != turn
                or session.owner[2] != getattr(context, 'user_id', None)):
            return {'error': 'Conversation ended'}
        if len(rows) != len(ids):
            if session.authorised:
                # Only the dedicated guarded API can block subsequent actions
                # in the same provider turn. Retain no candidate or request to
                # resolve; the marker also blocks a second clarification call.
                hold_unresolved_device(session)
                return {'error': 'Some choices are no longer accessible; resolve the devices again',
                        'question': DEVICE_NAME_QUESTION,
                        'note': 'Do not list or choose a subset or act. Wait for a fresh full request.'}
            return {'error': 'Some choices are no longer accessible; resolve the devices again'}
        if len({clean(row['label']) for row in rows}) != len(rows):
            return {'error': 'These devices have identical names and rooms. Ask for distinct names; do not guess'}
        question = 'Which device: ' + '; '.join(f"{i + 1}, {row['label']}" for i, row in enumerate(rows)) + '?'
    else:
        targets = list(session.entities[:5])
        rows = await candidates(hass, targets, context)
        if len(rows) != len(targets) or session.closed or session.forgotten or not session.running or session.turn != turn:
            return {'error': 'The temperature target is no longer accessible; resolve it again'}
        question = 'What temperature would you like?'
    previous = session.clarification
    request = (previous or {}).get('request') or resolution.get('request') or session.turn_text
    if not previous and session.correction and session.correction.get('previous_goal'):
        request = session.correction['previous_goal'] + '; correction: ' + session.turn_text
    attempts = previous.get('attempts', 0) if previous else 0
    session.pending = None  # a new target/value question is not a security confirmation
    session.clarification = {'kind': kind, 'choices': rows, 'request': request[:300], 'attempts': attempts,
                             'question': question, 'turn': session.turn,
                             'correction': deepcopy({k: v for k, v in (session.correction or {}).items() if k != 'previous_pending'})}
    session.question = question
    session.task_state = 'waiting'
    session.missing_detail = kind
    session.listen_reason = 'specific_clarification'
    return {'question': question, 'choices': rows, 'note': 'Ask exactly this question and wait. Do not act. Selection is not confirmation.'}


def selection(text, rows):
    """Exact named/numbered/room choices only; never match a substring or an affirmative."""
    raw = clean(text)
    said = re.sub(r'^(?:(?:no|actually|i meant|the)\s+)+', '', raw)
    matches = [i for i, row in enumerate(rows) if said and any(raw == clean(row[k]) or said == clean(row[k])
               for k in ('name', 'area', 'label') if row[k])]
    picked = None
    if said in ('both', 'both of them') and len(rows) == 2:
        picked = list(range(2))
    elif said in ('all', 'all of them'):
        picked = list(range(len(rows)))
    ordinal = {'first': 0, 'first one': 0, '1': 0, 'one': 0, 'second': 1, 'second one': 1, '2': 1, 'two': 1,
               'third': 2, 'third one': 2, '3': 2, 'fourth': 3, 'fourth one': 3, '4': 3, 'fifth': 4, 'fifth one': 4, '5': 4}
    if said in ordinal and ordinal[said] < len(rows):
        picked = [ordinal[said]]
    # A device called "Second" must not silently select a different numbered choice.
    if len(matches) > 1 or (matches and picked is not None and matches != picked):
        return None
    return matches or picked


async def consume(hass, session, text, context):
    """Return a local retry/stop or structured selection for the normal action path."""
    item = session.clarification
    if item is None:
        return None
    if session.owner[2] != getattr(context, 'user_id', None):
        return {'stop': 'This clarification belongs to a different user. Please start again.'}
    if item['kind'] == UNRESOLVED_DEVICE:
        return {'stop': DEVICE_NAME_QUESTION}
    from .sessions import COMMAND, INFORMATION
    temperature = None
    if item["kind"] == "temperature":
        temperature = re.fullmatch(
            r"\s*(?:set (?:it|the temperature) to )?(-?\d{1,3}(?:[.,]\d{1,2})?)"
            r"\s*(?:degrees?\s*)?(c|f|celsius|fahrenheit|°c|°f)?[.!? ]*", text, re.I)
    if temperature is None and (COMMAND.search(text) or INFORMATION.search(text)):
        session.clarification = None  # a new explicit request supersedes the unanswered question
        session.question = ''
        session.missing_detail = ''
        session.entities = []
        return None
    resolved = None
    old = item['choices']
    rows = await candidates(hass, [r['entity_id'] for r in old], context)
    if session.closed or session.forgotten or session.clarification is not item:
        return {'stop': 'That conversation has ended. Please start again.'}
    if rows != old:
        session.clarification = None
        return {'stop': 'The available device choices changed. Please ask again with the device name.'}
    if item['kind'] == 'device':
        indices = selection(text, rows)
        if indices is not None:
            resolved = {'entities': [rows[i]['entity_id'] for i in indices]}
    elif temperature:
        resolved = {'temperature': float(temperature[1].replace(',', '.')), 'unit': temperature[2] or None,
                    'entities': [row['entity_id'] for row in rows]}
    if resolved is not None:
        session.clarification = None
        session.pending = None
        session.clarification_resolution = {'request': item['request'], 'answer': text[:200], **resolved,
                                            'permission': 'selection only; require a new confirmation for sensitive actions'}
        session.correction = deepcopy(item.get('correction')) or None
        session.goal = item['request']
        session.command_turn = bool(COMMAND.search(item['request']))
        session.entities = resolved.get('entities', [])
        session.question = ''
        session.missing_detail = ''
        session.follow_up_context = None
        session.listen_reason = 'clarification_resolved'
        return {'resolved': True}
    item['attempts'] += 1
    if item['attempts'] >= 2:
        session.clarification = None
        return {'stop': 'I still need an exact device name or temperature. Please start again with the full request.'}
    return {'question': 'I could not match that answer. Please use a listed name or number. ' + item['question']}
