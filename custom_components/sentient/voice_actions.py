"""Per-request speech tracking and replies for verified guarded power commands."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import re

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
_NON_STANDALONE = re.compile(
    r"\b(?:on|off|and|or|then|after|before|until|when|while|if|unless|it|this|that|both|all|"
    r"i|oraz|lub|potem|następnie|jeśli|gdy|to|wszystkie)\b"
)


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
        from homeassistant.helpers import area_registry, entity_registry, floor_registry

        from . import phrases
        from .action_recovery import POWER_REPLIES
        from .focus import future_device_request
        from .llm_api import _exposed
        from .never import blocked

        asked = request.text.strip().casefold().removesuffix('.').removesuffix('!')
        match = next((m for pattern in _POWER_COMMANDS if (m := pattern.fullmatch(asked))), None)
        if match is None or _NON_STANDALONE.search(match['target']) or future_device_request(asked):
            return None
        power = 'on' if match['power'] in ('on', 'włącz') else 'off'
        target = match['target']
        if not re.fullmatch(r'(?:light|switch)\.\w+', target):
            names = {target}
            if match.groupdict().get('article'):
                names.add(f'the {target}')
            areas = area_registry.async_get(hass).async_list_areas()
            floors = floor_registry.async_get(hass).async_list_floors()
            if any(names.intersection({item.name.casefold(), *(a.casefold() for a in item.aliases)})
                   for item in (*areas, *floors)):
                return None
            registry = entity_registry.async_get(hass)
            resolve_aliases = getattr(entity_registry, 'async_get_entity_aliases', None)
            matches = []
            for state in hass.states.async_all():
                entry = registry.async_get(state.entity_id)
                aliases = (resolve_aliases(hass, entry) if resolve_aliases else entry.aliases) if entry else ()
                alias_match = any(alias.casefold() in names for alias in aliases)
                if (state.name.casefold() in names or alias_match) and _exposed(hass, state.entity_id):
                    matches.append(state)
            if len(matches) != 1 or matches[0].name.casefold() != target:
                return None
            target = matches[0].entity_id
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
