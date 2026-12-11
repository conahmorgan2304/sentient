"""Per-request speech tracking and replies for verified guarded power commands."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import re
import unicodedata

from homeassistant.core import State, valid_entity_id

from .control import PLAYBACK_AFTER, PLAYBACK_FROM, TRACK_FEATURES, TRACK_STATES as PLAYING

speech_attempt: ContextVar[dict | None] = ContextVar('sentient_speech_attempt', default=None)
ANNOUNCE_TIMEOUT = 12
BACKUP_TIMEOUT = 15


# Identifies the current provider call, even if Assist opens a different chat log.
acting_results: ContextVar[list | None] = ContextVar("sentient_acting_results", default=None)


_TARGET = r"(?P<target>[\w][\w .'’-]{0,79}?)"
_POWER_COMMANDS = (
    re.compile(rf"(?:turn|switch) (?P<power>on|off) (?P<article>the )?{_TARGET}"),
    re.compile(rf"(?:turn|switch) (?P<article>the )?{_TARGET} (?P<power>on|off)"),
    re.compile(rf"(?P<power>włącz|wyłącz) {_TARGET}"),
)
# Only normalise these variants after a dispatched action, never to choose a device.
_POST_DISPATCH_POLISH_POWER = re.compile(rf"(?P<power>wlacz|wylacz|zgaś|zgas) {_TARGET}")
# A description of one light by its position, with no room list or follow-up action.
_POLISH_LIGHT_LOCATION = re.compile(r"swiatlo (?P<location>(?:za|przy|nad|pod) [^\W\d_]+)")
_NON_STANDALONE = re.compile(
    r"\b(?:on|off|and|or|then|after|before|until|when|while|if|unless|it|this|that|both|all|"
    r"i|oraz|lub|potem|następnie|jeśli|gdy|to|wszystkie)\b"
)


def power_request(text, *, after_dispatch=False):
    """Recognise a single immediate power command."""
    from .focus import future_device_request

    asked = text.strip().casefold().removesuffix('.').removesuffix('!')
    if after_dispatch and (variant := _POST_DISPATCH_POLISH_POWER.fullmatch(asked)):
        verb = 'włącz' if variant['power'] == 'wlacz' else 'wyłącz'
        asked = f"{verb} {variant['target']}"
    match = next((m for pattern in _POWER_COMMANDS if (m := pattern.fullmatch(asked))), None)
    if match is not None and not _NON_STANDALONE.search(match['target']) and not future_device_request(asked):
        return match
    return None


def _fold_name(name):
    return ''.join(c for c in unicodedata.normalize('NFKD', name.casefold().replace('ł', 'l'))
                   if not unicodedata.combining(c))


def _power_target(hass, match, *, allow_alias=False):
    from homeassistant.helpers import area_registry, entity_registry, floor_registry

    from .llm_api import _exposed

    target = match['target']
    if re.fullmatch(r'(?:light|switch)\.\w+', target):
        return target
    key = _fold_name if allow_alias else str.casefold
    names = {key(target)}
    if match.groupdict().get('article'):
        names.add(key(f'the {target}'))
    areas = area_registry.async_get(hass).async_list_areas()
    floors = floor_registry.async_get(hass).async_list_floors()
    if any(names.intersection(key(name) for name in (item.name, *item.aliases)) for item in (*areas, *floors)):
        return None
    registry = entity_registry.async_get(hass)
    resolve_aliases = getattr(entity_registry, 'async_get_entity_aliases', None)
    matches = []
    for state in hass.states.async_all():
        entry = registry.async_get(state.entity_id)
        aliases = (resolve_aliases(hass, entry) if resolve_aliases else entry.aliases) if entry else ()
        if names.intersection(key(name) for name in (state.name, *aliases)) and _exposed(hass, state.entity_id):
            matches.append(state)
    if len(matches) == 1 and (allow_alias or matches[0].name.casefold() == target):
        return matches[0].entity_id
    return None


# Colours with one unmistakable RGB value. The guarded reply is offered only when the model sends exactly this.
COLOURS = {
    'red': [255, 0, 0], 'green': [0, 255, 0], 'blue': [0, 0, 255], 'yellow': [255, 255, 0], 'orange': [255, 165, 0],
    'purple': [128, 0, 128], 'pink': [255, 192, 203], 'cyan': [0, 255, 255], 'magenta': [255, 0, 255],
}
_PERCENT = r"(?P<pct>\d{1,3})(?: ?%| ?per ?cent| ?procent)"
_LIGHT_SETTINGS = (
    re.compile(rf"(?:set|change|dim|brighten|turn) (?P<article>the )?{_TARGET} to {_PERCENT}"),
    re.compile(rf"(?:set|change) (?:the )?brightness of (?P<article>the )?{_TARGET} to {_PERCENT}"),
    re.compile(rf"(?:set|change) (?P<article>the )?{_TARGET} brightness to {_PERCENT}"),
    re.compile(rf"ustaw {_TARGET} na {_PERCENT}"),
    re.compile(rf"ustaw jasno(?:ść|sc) {_TARGET} na {_PERCENT}"),
    re.compile(rf"(?:set|change|make|turn) (?P<article>the )?{_TARGET} (?:to )?(?P<colour>{'|'.join(COLOURS)})"),
)
_TRACK = r"(?:song|track|tune)"
TRACK_INTENTS = {'media_next_track': 'HassMediaNext', 'media_previous_track': 'HassMediaPrevious'}
_TRACK_PL = r"(?:utwór|utwor|piosenkę|piosenke|kawałek|kawalek)"
_ON = rf"(?: (?:on|in) (?P<article>the )?{_TARGET})?"
_ON_PL = rf"(?: na {_TARGET})?"
_TRACK_COMMANDS = (
    ('media_next_track', re.compile(rf"(?:(?:play|skip to|go to|put on) )?(?:the )?next {_TRACK}{_ON}")),
    ('media_next_track', re.compile(rf"skip (?:this |the |the current |current )?{_TRACK}{_ON}")),
    ('media_previous_track', re.compile(rf"(?:(?:play|skip to|go to|go back to|put on) )?(?:the )?previous {_TRACK}{_ON}")),
    ('media_previous_track', re.compile(rf"go back (?:a |one |1 )?{_TRACK}{_ON}")),
    ('media_next_track', re.compile(rf"(?:włącz |wlacz |puść |pusc )?(?:następny|nastepny|kolejny) {_TRACK_PL}{_ON_PL}")),
    ('media_previous_track', re.compile(rf"(?:włącz |wlacz |puść |pusc )?poprzedni {_TRACK_PL}{_ON_PL}")),
    # The feminine form ("piosenka") has different adjective endings than "utwór".
    ('media_next_track', re.compile(
        rf"(?:(?:następna|nastepna|kolejna) (?:piosenka|ścieżka|sciezka)|"
        rf"(?:włącz |wlacz |puść |pusc )?(?:następną|nastepna|kolejną|kolejna) (?:piosenk[ęe]|ścieżkę|sciezke)){_ON_PL}")),
    ('media_previous_track', re.compile(
        rf"(?:poprzednia (?:piosenka|ścieżka|sciezka)|(?:włącz |wlacz |puść |pusc )?poprzedni[ąa] (?:piosenk[ęe]|ścieżkę|sciezke)){_ON_PL}")),
)
_MUSIC = r"(?:music|song|track|tune|playback)"
_MUSIC_PL = r"(?:muzykę|muzyke|odtwarzanie)"
_PLAYBACK_COMMANDS = (
    ('media_pause', re.compile(rf"pause (?:the )?{_MUSIC}{_ON}")),
    ('media_play', re.compile(rf"(?:resume|unpause) (?:the )?{_MUSIC}{_ON}")),
    ('media_stop', re.compile(rf"stop (?:the )?{_MUSIC}{_ON}")),
    ('media_pause', re.compile(rf"wstrzymaj {_MUSIC_PL}{_ON_PL}")),
    ('media_play', re.compile(rf"wzn[óo]w {_MUSIC_PL}{_ON_PL}")),
    ('media_stop', re.compile(rf"zatrzymaj {_MUSIC_PL}{_ON_PL}")),
)


_RUN = r"(?:run|start|trigger|execute|launch)"
_KIND = r"(?P<kind>script|automation)"
_RUN_COMMANDS = (
    re.compile(rf"{_RUN} (?:the )?{_KIND} {_TARGET}"),
    re.compile(rf"{_RUN} (?:the )?{_TARGET} {_KIND}"),
    re.compile(rf"{_RUN} (?:the )?{_TARGET}"),
    re.compile(rf"uruchom (?:(?P<kind>skrypt|automatyzację|automatyzacje) )?{_TARGET}"),
)
_RUN_KIND = {'script': 'script', 'skrypt': 'script', 'automation': 'automation',
             'automatyzację': 'automation', 'automatyzacje': 'automation'}


def _asked(text):
    return text.strip().casefold().removesuffix('.').removesuffix('!')


def light_requests(text):
    """Every plain way to read one request to set a light's brightness or colour, as (match, settings)."""
    from .focus import future_device_request

    asked = _asked(text)
    if future_device_request(asked):
        return []
    found = []
    for pattern in _LIGHT_SETTINGS:
        match = pattern.fullmatch(asked)
        if match is None or _NON_STANDALONE.search(match['target']):
            continue
        if 'colour' in match.groupdict() and match['colour']:
            found.append((match, {'rgb_color': list(COLOURS[match['colour']])}))
        elif 1 <= int(match['pct']) <= 100:
            found.append((match, {'brightness_pct': int(match['pct'])}))
    return found


# "pause the music in 10 minutes" names a time, not a player.
_DURATION = re.compile(r"\b\d+ (?:seconds?|secs?|minutes?|mins?|hours?|hrs?|sekund\w*|minut\w*|godzin\w*)\b")


def _media_request(text, commands):
    from .focus import future_device_request

    asked = _asked(text)
    if future_device_request(asked):
        return None
    for action, pattern in commands:
        match = pattern.fullmatch(asked)
        if (match is not None and not _NON_STANDALONE.search(match['target'] or '')
                and not _DURATION.search(match['target'] or '')):
            return action, match
    return None


# A name that runs on into a time ("the bedtime script tomorrow") is a request for later, not for a script's name.
_LATER = re.compile(r"\b(?:tomorrow|tonight|later|every|daily|weekly|jutro|dzisiaj|dziś|codziennie)\b|\bat \d|\d ?(?:am|pm)\b|o'clock")


def run_request(text):
    """One plain request to run a script or trigger an automation by name, as a match; the kind is optional."""
    from .focus import future_device_request

    asked = _asked(text or '')
    if future_device_request(asked):
        return None
    for pattern in _RUN_COMMANDS:
        match = pattern.fullmatch(asked)
        target = match['target'] if match else ''
        if (match is not None and not _NON_STANDALONE.search(target) and not _DURATION.search(target)
                and not _LATER.search(target)):
            return match
    return None


def _run_target(hass, match):
    """The one exposed script or automation this request names, or None when the name is shared or unknown."""
    from homeassistant.helpers import entity_registry

    from .llm_api import _exposed

    target = match['target'].casefold()
    kind = _RUN_KIND.get((match.groupdict().get('kind') or '').casefold())
    if re.fullmatch(r'(?:script|automation)\.\w+', target):
        return target if (kind in (None, target.partition('.')[0])) and hass.states.get(target) else None
    registry = entity_registry.async_get(hass)
    resolve_aliases = getattr(entity_registry, 'async_get_entity_aliases', None)
    matches = []
    for state in hass.states.async_all():
        entry = registry.async_get(state.entity_id)
        aliases = (resolve_aliases(hass, entry) if resolve_aliases else entry.aliases) if entry else ()
        if target in {name.casefold() for name in (state.name, *aliases)} and _exposed(hass, state.entity_id):
            matches.append(state)
    if kind:
        matches = [state for state in matches if state.domain == kind]
    return matches[0].entity_id if len(matches) == 1 and matches[0].domain in ('script', 'automation') else None


def runnable_request(hass, text, entity_id):
    """Whether these exact words plainly ask for this script or automation and nothing else."""
    match = run_request(text)
    return match is not None and _run_target(hass, match) == entity_id


def track_request(text):
    """One plain request for the next or previous track, as (action, match); a target name is optional."""
    return _media_request(text, _TRACK_COMMANDS)


def playback_request(text):
    """One plain request to pause, resume or stop the music, as (action, match); a target name is optional."""
    return _media_request(text, _PLAYBACK_COMMANDS)


def quiet_candidate(text, *, guarded=False):
    """Whether this request could end in a verified, silent confirmation."""
    return bool(power_request(text, after_dispatch=True) or track_request(text)
                or (guarded and (light_requests(text) or playback_request(text) or run_request(text))))


POWER_INTENTS = {'HassTurnOn': 'on', 'HassTurnOff': 'off'}


def _one_letter_typo(asked, name):
    """A single letter substitution in a multi-word name, never a target resolver."""
    a, b = _fold_name(asked).split(), _fold_name(name).split()
    if len(a) < 2 or len(a) != len(b) or not all(word.isalpha() for word in a + b):
        return False
    differences = [(x, y) for x, y in zip(a, b) if x != y]
    if len(differences) != 1:
        return False
    x, y = differences[0]
    return len(x) == len(y) >= 4 and sum(i != j for i, j in zip(x, y)) == 1


def _unambiguous_typo(hass, asked, state):
    """Only explain a reported light, without treating spelling similarity as intent."""
    from homeassistant.helpers import area_registry, entity_registry, floor_registry

    if not _one_letter_typo(asked, state.name):
        return False

    def competes(name):
        return bool(name) and (_fold_name(name) == _fold_name(asked) or _one_letter_typo(asked, name))

    rooms = (*area_registry.async_get(hass).async_list_areas(), *floor_registry.async_get(hass).async_list_floors())
    if any(competes(name) for room in rooms for name in (room.name, *room.aliases)):
        return False
    # Include hidden/unexposed and unavailable names; ambiguity isn't permission to
    # explain someone else's device. None of these competing names is returned.
    if any(other.entity_id != state.entity_id and competes(other.name) for other in hass.states.async_all()):
        return False
    registry = entity_registry.async_get(hass)
    resolve_aliases = getattr(entity_registry, 'async_get_entity_aliases', None)
    for entry in registry.entities.values():
        if entry.entity_id == state.entity_id:
            continue
        # Recent HA versions can store a computed-name sentinel in aliases.
        aliases = resolve_aliases(hass, entry) if resolve_aliases else entry.aliases
        if any(competes(name) for name in (entry.name, entry.original_name, *aliases)):
            return False
    return True


@dataclass
class NativeLightEvidence:
    """One typed Polish request's native power receipt, not a new control path."""

    rt: object
    options: dict
    stamp: tuple
    power: str
    user_id: str
    dispatches: list = field(default_factory=list)
    tool_count: int = 0
    receipt_target: str | None = None
    mixed: bool = False

    @classmethod
    def start(cls, hass, rt, request):
        from .request_evidence import privacy_stamp
        from .voice_id import private_history

        if (rt is None or not request.context.user_id or request.device_id or request.satellite_id
                or (request.language or '').lower().split('-')[0] != 'pl'
                or private_history(rt, request.device_id)
                or (match := power_request(request.text, after_dispatch=True)) is None
                or match['power'] not in ('włącz', 'wyłącz')
                or len(match['target'].split()) < 2
                or _power_target(hass, match, allow_alias=True) is not None):
            return None
        if not cls.session_clear(request):
            return None
        return cls(rt, rt.options, privacy_stamp(rt), 'on' if match['power'] == 'włącz' else 'off',
                   request.context.user_id)

    @staticmethod
    def session_clear(request):
        from .sessions import current_session

        session = current_session.get()
        return session is None or (not (session.pending or session.clarification or session.closed or session.forgotten)
                                   and session.owner == (request.device_id, request.satellite_id, request.context.user_id))

    def dispatch(self, event, turn_id):
        """Allow one native generic turn service forwarding to one light, or a direct light call."""
        if self.mixed:
            return
        domain, service, data = (event.data[k] for k in ('domain', 'service', 'service_data'))
        target = data.get('entity_id')
        if isinstance(target, (list, tuple)) and len(target) == 1:
            target = target[0]
        if (event.context.id != turn_id or domain not in ('homeassistant', 'light')
                or service != 'turn_' + self.power or set(data) != {'entity_id'}
                or not isinstance(target, str) or not target.startswith('light.') or not valid_entity_id(target)
                or len(self.dispatches) >= 2):
            self.mixed = True
        else:
            self.dispatches.append((domain, target))

    def observe(self, event, turn_id):
        old, new = event.data['old_state'], event.data['new_state']
        if (self.dispatches[-1:] != [('light', new.entity_id)] or event.context.id != turn_id
                or old.state != ('off' if self.power == 'on' else 'on') or new.state != self.power):
            self.mixed = True

    def tool_result(self, intent_name, content, log):
        self.tool_count += 1
        if self.tool_count != 1 or POWER_INTENTS.get(intent_name) != self.power or log is None:
            return
        # Only a matching call in this turn, not a matching ID in past chat.
        for message in reversed(log.content):
            if getattr(message, 'role', None) == 'user':
                return
            if calls := getattr(message, 'tool_calls', None):
                if (getattr(message, 'agent_id', None) != content.get('agent_id') or len(calls) != 1
                        or calls[0].id != content.get('tool_call_id')
                        or calls[0].tool_name != content.get('tool_name') or calls[0].external):
                    return
                break
        else:
            return
        if 'result' in content:
            envelope = content['result']
            if not isinstance(envelope, dict) or envelope.get('error') is not False:
                return
            payload = envelope.get('data')
            if 'tool_result' in content and content['tool_result'] != payload:
                return
        else:
            payload = content.get('tool_result')
        if (not isinstance(payload, dict) or payload.get('response_type') != 'action_done'
                or payload.get('error', False) is not False):
            return
        data = payload.get('data')
        if (not isinstance(data, dict) or data.get('failed') != []
                or not isinstance(success := data.get('success'), list) or len(success) != 1
                or data.get('targets', []) not in ([], success)):
            return
        target = success[0]
        if isinstance(target, dict) and target.get('type') == 'entity':
            self.receipt_target = target.get('id')

    def verified(self, hass, request, state, asked):
        from homeassistant.helpers import entity_registry

        from .llm_api import _runtime
        from .presence import area_of
        from .request_evidence import privacy_stamp
        from .voice_id import private_history

        eid = state.entity_id
        entry = entity_registry.async_get(hass).async_get(eid)
        profiles = getattr(self.rt, 'profiles', None)
        return (self.tool_count == 1 and not self.mixed and self.receipt_target == eid
                and self.dispatches in ([('light', eid)], [('homeassistant', eid), ('light', eid)])
                and _runtime(hass) is self.rt and self.rt.options is self.options
                and privacy_stamp(self.rt) == self.stamp and not private_history(self.rt, request.device_id)
                and request.context.user_id == self.user_id and not request.device_id and not request.satellite_id
                and self.session_clear(request)
                and not any(state.attributes.get(key) for key in ('group_members', 'is_group', 'assumed_state'))
                and (entry is None or (not entry.hidden_by and not entry.disabled_by
                                       and entry.platform not in ('group', 'template', 'light_group')))
                and not (profiles and (profiles.for_area(area_of(hass, eid)) or {}).get('private'))
                and _unambiguous_typo(hass, asked, state))


async def verified_power_report(hass, request, attempt, *, quiet=False):
    """Return a verified power change and whether it confirms the requested target."""
    from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ

    from .llm_api import _exposed
    from .never import blocked

    results = attempt.get('tool_results', ())
    if len(results) != 1 or (match := power_request(request.text, after_dispatch=True)) is None:
        return None
    name, payload = results[0]
    power = 'on' if match['power'] in ('on', 'włącz') else 'off'
    data = payload.get('data')
    if (POWER_INTENTS.get(name) != power or payload.get('response_type') != 'action_done'
            or payload.get('error') or not isinstance(data, dict) or data.get('failed') != []
            or not isinstance(success := data.get('success'), list) or len(success) != 1):
        return None
    target = success[0]
    if not isinstance(target, dict) or target.get('type') != 'entity':
        return None
    eid = target.get('id')
    if not isinstance(eid, str) or eid.partition('.')[0] not in ('light', 'switch'):
        return None
    if quiet and eid.startswith('switch.') and power == 'on':
        return None  # turning switches on can have effects beyond the reported state
    requested = _power_target(hass, match, allow_alias=True)
    # An initially unresolved native-light request cannot become a complete
    # confirmation because a name or alias changed after dispatch.
    if requested is not None and attempt.get('native_light') is not None:
        return None
    changes = attempt.get('power_changes', {})
    if quiet and len(changes) != 1:
        return None
    location = typo = None
    if requested != eid:
        # Report the actual light state only for a single, immediate descriptive request.
        # A different resolved target is a mismatch, even if this light genuinely changed.
        if (requested is not None or match['power'] not in ('włącz', 'wyłącz') or not eid.startswith('light.')
                or len(changes) != 1):
            return None
        location = _POLISH_LIGHT_LOCATION.fullmatch(_fold_name(match['target']))
        if location is None:
            # A near spelling match is not proof of the intended target. Only
            # the observed state may be reported, never a full or silent success.
            if quiet or not (typo := attempt.get('native_light')) or not request.context.user_id:
                return None
    if data.get('targets') and data['targets'] != success:
        return None
    if user_id := request.context.user_id:
        user = await hass.auth.async_get_user(user_id)
        if (user is None or not user.is_active or not user.permissions.check_entity(eid, POLICY_READ)
                or (typo is not None and not user.permissions.check_entity(eid, POLICY_CONTROL))):
            return None
    state = hass.states.get(eid)
    if (state is not None and state.state == power and state is changes.get(eid)
            and not state.attributes.get('entity_id')  # a group's aggregate power can hide failed members
            and (location is None or _fold_name(state.name).endswith(' ' + location['location']))
            and (typo is None or typo.verified(hass, request, state, match['target']))
            and _exposed(hass, eid) and not blocked(hass, eid)):
        return state.name, power, requested == eid
    return None


@dataclass
class TrackEvidence:
    """Evidence of one skip dispatch and, when available, its playback result."""

    action: str
    entity_id: str | None
    named: bool
    dispatched_target: str | None = None
    service_context: str | None = None
    dispatch_count: int = 0
    changed_state: State | None = None
    mixed: bool = False
    acknowledged_target: str | None = None
    tool_count: int = 0
    sentient_completed: bool = False

    @classmethod
    def start(cls, hass, parsed):
        action, match = parsed
        target = _power_target(hass, match, allow_alias=True) if match['target'] else _only_active_player(hass, action)
        if target is not None and not _usable(hass, target, ('media_player',), action, ''):
            target = None
        return cls(action, target, bool(match['target']))

    def dispatch(self, event):
        self.dispatch_count += 1
        data = event.data['service_data']
        if self.dispatch_count != 1 or event.data['service'] != self.action or set(data) != {'entity_id'}:
            return
        target = data['entity_id']
        if isinstance(target, (list, tuple)) and len(target) == 1:
            target = target[0]
        if isinstance(target, str) and target.startswith('media_player.') and valid_entity_id(target):
            self.dispatched_target = target
            self.service_context = event.context.id

    def tool_result(self, intent_name, content, log):
        """Accept a receipt only for an executed native intent in this call's chat log."""
        self.tool_count += 1
        if self.tool_count != 1 or intent_name != TRACK_INTENTS[self.action] or log is None:
            return
        if not any(
            len(calls) == 1 and calls[0].id == content['tool_call_id'] and calls[0].tool_name == content['tool_name']
            and not calls[0].external
            for message in reversed(log.content) if getattr(message, 'agent_id', None) == content['agent_id']
            if (calls := getattr(message, 'tool_calls', None))
        ):
            return
        if 'result' in content:
            envelope = content['result']
            if not isinstance(envelope, dict) or envelope.get('error') is not False:
                return
            payload = envelope.get('data')
        else:
            payload = content.get('tool_result')
        if (not isinstance(payload, dict) or payload.get('response_type') != 'action_done'
                or payload.get('error', False) is not False):
            return
        data = payload.get('data')
        if (not isinstance(data, dict) or data.get('failed') != []
                or not isinstance(success := data.get('success'), list) or len(success) != 1
                or data.get('targets', []) not in ([], success)):
            return
        target = success[0]
        if isinstance(target, dict) and target.get('type') == 'entity' and isinstance(target.get('id'), str):
            self.acknowledged_target = target['id']

    def observe(self, event):
        if (self.service_context is None or self.dispatched_target != self.entity_id
                or event.context.id != self.service_context
                or event.data['entity_id'] != self.entity_id):
            return
        old, new = event.data['old_state'], event.data['new_state']
        if (old is not None and new is not None and old.state in PLAYING and new.state in PLAYING
                and any(old.attributes.get(key) not in (None, '') and new.attributes.get(key) not in (None, '')
                        and old.attributes[key] != new.attributes[key]
                        for key in ('media_content_id', 'media_title', 'media_track'))):
            self.changed_state = new

    async def reply(self, hass, request, language):
        """Report a verified skip or the native intent's acknowledgement of its dispatch."""
        from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ

        from . import phrases
        from .llm_api import _exposed
        from .never import blocked

        target = self.dispatched_target
        if self.mixed or self.dispatch_count != 1 or target is None or self.tool_count > 1:
            return None
        if (self.named or self.entity_id is not None) and self.entity_id != target:
            return None
        acknowledged = self.acknowledged_target == target
        if not acknowledged and (self.changed_state is None or (self.tool_count and not self.sentient_completed)):
            return None
        if user_id := request.context.user_id:
            user = await hass.auth.async_get_user(user_id)
            if (user is None or not user.is_active or not user.permissions.check_entity(target, POLICY_READ)
                    or not user.permissions.check_entity(target, POLICY_CONTROL)):
                return None
        await phrases.async_load(hass, language)
        state = hass.states.get(target)
        if (state is None or state.attributes.get('entity_id') or state.attributes.get('group_members')
                or not _exposed(hass, target) or blocked(hass, target)):
            return None
        verified = state is self.changed_state and _usable(hass, target, ('media_player',), self.action, '')
        if not verified and not acknowledged:
            return None
        text = phrases.label(TRACK_REPLIES[self.action], language).format(a=state.name)
        if not verified:
            text += ' ' + phrases.label("I couldn't verify playback.", language)
        return text, verified


def pure_power_confirmation(text, name, power):
    """Accept only normal acknowledgements with no additional information to lose."""
    if not text:
        return False
    text = ' '.join(text.casefold().replace('’', "'").split()).rstrip('.!')
    target = ' '.join(name.casefold().replace('’', "'").split())
    verb = 'włączono' if power == 'on' else 'wyłączono'
    other = 'włączyłem' if power == 'on' else 'wyłączyłem'
    return text in {
        'done', 'gotowe', f'{target} is {power}',
        f"i've turned {target} {power}", f"i've turned the {target} {power}",
        f"turned {power} {target}", f"turned {power} the {target}",
        f"turned {target} {power}", f"turned the {target} {power}",
        f"{verb} {target}", f"{other} {target}",
    }


@dataclass
class GuardedPowerReply:
    """A candidate for one reply to one exact, plain device command.

    The command is a light or switch power change, a light's brightness or colour, a track skip, pause, resume or stop, or starting one named script or automation.
    The reply is offered only when the model makes exactly the one expected call and the device then reports the result.
    """

    entity_id: str
    power: str
    template: str
    text: str = ''
    action: str = ''
    settings: dict = field(default_factory=dict)

    @property
    def operation(self):
        return self.action or f'turn_{self.power}'

    @property
    def expected(self):
        return {'actions': [{'entity_id': self.entity_id, 'action': self.operation, **self.settings}]}

    @property
    def hint(self):
        if not self.action and not self.settings:
            return (f"\nExact device named in this request: {self.entity_id}. For this single power command you can use "
                    "that ID with sentient_control directly. If anything needs clarification, follow the usual "
                    "conversation rules.")
        return (f"\nExact device named in this request: {self.entity_id}. For this single command call sentient_control "
                f"once with exactly this action and nothing else: {json.dumps(self.expected['actions'][0])}. If anything "
                "needs clarification, follow the usual conversation rules.")

    def state_ok(self, state):
        """Whether the device's own report fits the command (a track change leaves a player playing or paused)."""
        if state is None:
            return False
        if self.power:
            return state.state == self.power
        if state.domain in ('script', 'automation'):
            return state.state in ('on', 'off') if state.domain == 'script' else state.state == 'on'
        return state.state in PLAYBACK_AFTER.get(self.action, PLAYING)

    @staticmethod
    def supports(log, conversation_id):
        return (log is not None and log.conversation_id == conversation_id and log.delta_listener is None
                and hasattr(log, 'llm_input_provided_index') and hasattr(log, '__dict__')
                and 'async_add_delta_content_stream' not in vars(log)
                and hasattr(log, 'async_add_delta_content_stream'))

    @classmethod
    async def prepare(cls, hass, request, language, *, scripts=False):
        from homeassistant.auth.permissions.const import POLICY_READ

        if (match := power_request(request.text)) is not None:
            if (target := _power_target(hass, match)) is None:
                return None
            power = 'on' if match['power'] in ('on', 'włącz') else 'off'
            candidate = dict(entity_id=target, power=power, template=_power_template(power))
            domains = ('light', 'switch')
            pct = None
        elif light := next(((m, settings) for m, settings in light_requests(request.text)
                            if _power_target(hass, m) is not None), None):
            target = _power_target(hass, light[0])
            settings = light[1]
            pct = settings.get('brightness_pct')
            candidate = dict(entity_id=target, power='on', settings=settings, action='turn_on',
                             template=COLOUR_REPLY if 'rgb_color' in settings else BRIGHTNESS_REPLY)
            domains = ('light',)
        elif (track := track_request(request.text) or playback_request(request.text)) is not None:
            action, match = track
            target = _power_target(hass, match) if match['target'] else _only_active_player(hass, action)
            if target is None:
                return None
            candidate = dict(entity_id=target, power='', action=action, template=TRACK_REPLIES[action])
            domains = ('media_player',)
            pct = None
        elif (scripts and (run := run_request(request.text)) is not None
              and (target := _run_target(hass, run)) is not None):
            candidate = dict(entity_id=target, power='', action='turn_on' if target.startswith('script.') else 'trigger',
                             template=RUN_REPLY)
            domains = ('script', 'automation')
            pct = None
        else:
            return None
        if not _usable(hass, target, domains, candidate['action'] if 'action' in candidate else '', candidate['power']):
            return None
        if user_id := request.context.user_id:
            user = await hass.auth.async_get_user(user_id)
            if user is None or not user.is_active or not user.permissions.check_entity(target, POLICY_READ):
                return None

        template = candidate['template']
        if language and language.lower().replace('_', '-').split('-')[0] != 'en':
            from . import phrases

            dictionary = await phrases.async_load(hass, language)
            if dictionary is None or template not in dictionary.exact:
                return None
            template = dictionary.exact[template]
        if pct is not None:
            template = template.replace('{b}', str(pct))
        return cls(**{**candidate, 'template': template})

    @contextmanager
    def reply_round(self, log, agent_id, session, request, *, allowed):
        """Offer a local answer after the entire response stream and its tools have finished."""
        if session is None or not self.supports(log, session.id):
            yield
            return
        original = log.async_add_delta_content_stream
        previous = session.last_action

        async def add_content(provider_id, stream, *args, **kwargs):
            async for content in original(provider_id, stream, *args, **kwargs):
                yield content
            if provider_id == agent_id and allowed():
                if reply := self._answer(log, agent_id, session, previous, request):
                    log.async_add_assistant_content_without_tools(reply)
                    yield reply

        # Scope the wrapper to this Assist chat log. The provider can consume the
        # answer as normal chat content and sees no outstanding tool results.
        log.async_add_delta_content_stream = add_content
        try:
            yield
        finally:
            del log.async_add_delta_content_stream

    def _answer(self, log, agent_id, session, previous, request):
        from homeassistant.components import conversation

        from .action_recovery import outcome_text
        from .llm_api import _exposed
        from .sessions import GUARDED_API

        if (self.text or log is None or log.delta_listener is not None or log.llm_api is None
                or log.llm_api.api.id != GUARDED_API or session.closed or session.pending or session.clarification
                or session.last_action is previous):
            return
        index = getattr(log, 'llm_input_provided_index', 0)
        if index < 2 or len(log.content) != index + 2:
            return  # Only the first provider round, containing exactly one tool call and its result.
        user, assistant, result = log.content[index - 1:]
        if (not isinstance(user, conversation.UserContent) or user.content != request.text or getattr(user, 'attachments', None)
                or not isinstance(assistant, conversation.AssistantContent) or assistant.agent_id != agent_id
                or assistant.content or len(assistant.tool_calls or ()) != 1
                or not isinstance(result, conversation.ToolResultContent) or result.agent_id != agent_id):
            return
        call, = assistant.tool_calls
        if (call.external or call.tool_name != 'sentient_control' or result.tool_name != call.tool_name
                or result.tool_call_id != call.id or call.tool_args != self.expected):
            return
        tool_result = getattr(result, 'result', None)
        outcome = tool_result.data if tool_result is not None else result.tool_result
        # Tie the response to this guarded dispatch, never to an earlier action or a cached readback.
        if (not isinstance(outcome, dict) or outcome is not session.last_action or outcome.get('already_pending')
                or outcome.get('actions') != [{'entity_id': self.entity_id, 'status': 'verified'}]):
            return
        state = log.hass.states.get(self.entity_id)
        if self.state_ok(state) and _exposed(log.hass, self.entity_id):
            self.text = outcome_text(log.hass, outcome, verified_template=self.template)
            return conversation.AssistantContent(agent_id=agent_id, content=self.text)


RUN_REPLY = 'Home Assistant started {a}.'
BRIGHTNESS_REPLY = 'Home Assistant reports that {a} is at {b}%.'
COLOUR_REPLY = 'Home Assistant reports that {a} has changed colour.'
TRACK_REPLIES = {'media_next_track': 'Home Assistant sent the next-track command to {a}.',
                 'media_previous_track': 'Home Assistant sent the previous-track command to {a}.',
                 'media_pause': 'Home Assistant reports that {a} is paused.',
                 'media_play': 'Home Assistant reports that {a} is playing.',
                 'media_stop': 'Home Assistant reports that {a} has stopped.'}


def _power_template(power):
    from .action_recovery import POWER_REPLIES

    return POWER_REPLIES[power]


def _only_active_player(hass, action):
    """The one exposed player in a state that suits the command, when nothing else makes the request ambiguous."""
    from .llm_api import _exposed

    active = [state.entity_id for state in hass.states.async_all('media_player')
              if state.state in PLAYBACK_FROM.get(action, PLAYING) and _exposed(hass, state.entity_id)]
    return active[0] if len(active) == 1 else None


def local_track_target(hass, action, match):
    """Resolve one safe player. A room, multiple active players or a group needs the normal route."""
    target = _power_target(hass, match) if match['target'] else _only_active_player(hass, action)
    if not target or not _usable(hass, target, ('media_player',), action, ''):
        return None
    state = hass.states.get(target)
    if state.attributes.get('entity_id') or state.attributes.get('group_members'):
        return None
    return target


def _usable(hass, target, domains, action, power):
    """Exposed, not never-touch, and in a state that suits the command."""
    from .llm_api import _exposed
    from .never import blocked

    state = hass.states.get(target)
    if state is None or state.domain not in domains or not _exposed(hass, target) or blocked(hass, target):
        return False
    if state.domain == 'media_player':
        return (state.state in PLAYBACK_FROM.get(action, PLAYING)
                and int(state.attributes.get('supported_features') or 0) & TRACK_FEATURES[action] != 0)
    if state.state not in ('on', 'off'):
        return False
    if state.domain in ('script', 'automation'):
        # An idle script, or an enabled automation: one that is already running may refuse to start again.
        return state.state == ('off' if state.domain == 'script' else 'on')
    # Guarded control always requires a separate confirmation to turn on a switch.
    return state.domain == 'light' or (state.domain == 'switch' and power == 'off')
