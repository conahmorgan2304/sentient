"""Per-request speech tracking and replies for verified guarded power commands."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import re
import unicodedata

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
_ASCII_POLISH_POWER = re.compile(rf"(?P<power>wlacz|wylacz) {_TARGET}")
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
    if after_dispatch and (ascii_match := _ASCII_POLISH_POWER.fullmatch(asked)):
        verb = 'włącz' if ascii_match['power'] == 'wlacz' else 'wyłącz'
        asked = f"{verb} {ascii_match['target']}"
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


POWER_INTENTS = {'HassTurnOn': 'on', 'HassTurnOff': 'off'}


async def verified_power_report(hass, request, attempt, *, quiet=False):
    """Return a verified power change and whether it confirms the requested target."""
    from homeassistant.auth.permissions.const import POLICY_READ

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
    changes = attempt.get('power_changes', {})
    if quiet and len(changes) != 1:
        return None
    location = None
    if requested != eid:
        # Report the actual light state only for a single, immediate descriptive request.
        # A different resolved target is a mismatch, even if this light genuinely changed.
        if (requested is not None or match['power'] not in ('włącz', 'wyłącz') or not eid.startswith('light.')
                or len(changes) != 1 or not (location := _POLISH_LIGHT_LOCATION.fullmatch(_fold_name(match['target'])))):
            return None
    if data.get('targets') and data['targets'] != success:
        return None
    if user_id := request.context.user_id:
        user = await hass.auth.async_get_user(user_id)
        if user is None or not user.is_active or not user.permissions.check_entity(eid, POLICY_READ):
            return None
    state = hass.states.get(eid)
    if (state is not None and state.state == power and state is changes.get(eid)
            and not state.attributes.get('entity_id')  # a group's aggregate power can hide failed members
            and (location is None or _fold_name(state.name).endswith(' ' + location['location']))
            and _exposed(hass, eid) and not blocked(hass, eid)):
        return state.name, power, requested == eid
    return None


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
    """A candidate for one reply to one exact device power command."""

    entity_id: str
    power: str
    template: str
    text: str = ''

    @staticmethod
    def supports(log, conversation_id):
        return (log is not None and log.conversation_id == conversation_id and log.delta_listener is None
                and hasattr(log, 'llm_input_provided_index') and hasattr(log, '__dict__')
                and 'async_add_delta_content_stream' not in vars(log)
                and hasattr(log, 'async_add_delta_content_stream'))

    @classmethod
    async def prepare(cls, hass, request, language):
        from homeassistant.auth.permissions.const import POLICY_READ
        from . import phrases
        from .action_recovery import POWER_REPLIES
        from .llm_api import _exposed
        from .never import blocked

        match = power_request(request.text)
        if match is None or (target := _power_target(hass, match)) is None:
            return None
        power = 'on' if match['power'] in ('on', 'włącz') else 'off'
        state = hass.states.get(target)
        if (state is None or state.state not in ('on', 'off')
                or not _exposed(hass, target) or blocked(hass, target)):
            return None
        # Guarded control always requires a separate confirmation to turn on a switch.
        if state.domain != 'light' and (state.domain != 'switch' or power != 'off'):
            return None
        if user_id := request.context.user_id:
            user = await hass.auth.async_get_user(user_id)
            if user is None or not user.is_active or not user.permissions.check_entity(target, POLICY_READ):
                return None

        template = POWER_REPLIES[power]
        if language and language.lower().replace('_', '-').split('-')[0] != 'en':
            dictionary = await phrases.async_load(hass, language)
            if dictionary is None or template not in dictionary.exact:
                return None
            template = dictionary.exact[template]
        return cls(target, power, template)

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
                or result.tool_call_id != call.id or call.tool_args != {'actions': [
                    {'entity_id': self.entity_id, 'action': f'turn_{self.power}'},
                ]}):
            return
        tool_result = getattr(result, 'result', None)
        outcome = tool_result.data if tool_result is not None else result.tool_result
        # Tie the response to this guarded dispatch, never to an earlier action or a cached readback.
        if (not isinstance(outcome, dict) or outcome is not session.last_action or outcome.get('already_pending')
                or outcome.get('actions') != [{'entity_id': self.entity_id, 'status': 'verified'}]):
            return
        state = log.hass.states.get(self.entity_id)
        if state is not None and state.state == self.power and _exposed(log.hass, self.entity_id):
            self.text = outcome_text(log.hass, outcome, verified_template=self.template)
            return conversation.AssistantContent(agent_id=agent_id, content=self.text)
