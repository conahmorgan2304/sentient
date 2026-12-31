"""Optional guarded API: replaces Assist + Sentient for a dedicated conversation agent."""
from __future__ import annotations

import voluptuous as vol
from homeassistant.helpers import llm

from .llm_api import SentientAPI, _exposed, _household_private, _runtime, _Tool, _read_only
from .sessions import current_session, CONF_SESSIONS, GUARDED_API
from .control import ACTIONS, advertised_effects
from .evidence import describe_state, visible_for_monitoring

# Explicit whitelist: no arbitrary routine, scene, rule, offer or heating execution.
SAFE_TOOLS = {'sentient_remember', 'sentient_correction', 'sentient_recall', 'sentient_forget',
              'sentient_security_event', 'sentient_security_feedback',
              'sentient_house_check', 'sentient_conversations', 'sentient_why', 'sentient_security',
              'sentient_energy', 'sentient_timeline', 'sentient_visitors', 'sentient_watches',
              'sentient_routines', 'sentient_heating', 'sentient_night_watch', 'sentient_weekly_report',
              'sentient_remind', 'sentient_watch', 'sentient_cancel_watch', 'sentient_dismiss_reminders', 'sentient_follow_up',
              'sentient_look', 'sentient_what_happened', 'sentient_briefing', 'sentient_announce',
              'sentient_quiet', 'sentient_shush', 'sentient_find_phone', 'sentient_zone_reminder'}


_TASK_STATES = {'in_progress': 'in_progress', 'waiting': 'waiting', 'completed': 'completed', 'done': 'completed',
                'complete': 'completed', 'finished': 'completed', 'pending': 'waiting', 'started': 'in_progress',
                'active': 'in_progress', 'ongoing': 'in_progress', 'open': 'in_progress'}


def _task_state(value: str) -> str | None:
    """The three task states, taking near-misses ('done', 'pending'…) rather than failing the call.

    17 Nov: a call with another word for one of them failed the whole tool and had to be put right on a retry.
    """
    return _TASK_STATES.get(str(value or '').strip().lower().replace(' ', '_').replace('-', '_'))


class _SessionParameters(vol.Schema):
    """Treat null notes as empty, while advertising and validating the same string fields."""

    def __call__(self, data):
        # HA passes raw tool arguments through to Sentient. A null note means
        # that nothing is missing, not that a device action was authorised.
        if isinstance(data, dict):
            data = {key: "" if key in ("goal", "topic", "question", "missing_detail") and value is None else value
                    for key, value in data.items()}
        return super().__call__(data)


class SessionTool(_Tool):
    name = 'sentient_session'
    description = ('Track the current goal, topic, selected entities, missing detail and task state. '
                   'If the current session already shows the goal and topic, do not call this to repeat them. '
                   'Use active true for information, security, health or system discussions, or an explicit '
                   'request to talk. Do not open discussions for device commands. A completed task does not '
                   'close a discussion: only the user ends it. For a single command, ask a question only '
                   'when clarification or confirmation is necessary; otherwise finish without a question. '
                   'On a correction, update the existing goal and entities; do not repeat a completed action.')
    parameters = _SessionParameters({vol.Optional('active'): bool, vol.Optional('topic'): str,
                             vol.Optional('entities'): [str], vol.Optional('question'): str,
                             vol.Optional('goal'): str, vol.Optional('missing_detail'): str,
                             vol.Optional('task_state'): _task_state})

    async def async_call(self, hass, tool_input, llm_context):
        rt, session = _runtime(hass), current_session.get()
        if rt is None or session is None or not session.running or session.closed:
            return {'error': 'Use the Sentient with backup agent for sessions'}
        if not rt.options.get(CONF_SESSIONS):
            return {'error': 'Conversation sessions are disabled'}
        a = tool_input.tool_args
        if a.get('active') and not session.command_turn:
            session.active = True
            session.mode = 'discussion'
        for key in ('goal', 'missing_detail'):
            if key in a:
                setattr(session, key, a[key][:200])
        if a.get('task_state'):
            session.task_state = a['task_state']
        if 'topic' in a:
            session.topic = a['topic'][:200]
        if 'entities' in a:
            session.entities = [e for e in a['entities'][:20] if hass.states.get(e)]
        if 'question' in a:
            session.question = a['question'][:300]
        return session.describe()


class ClarifyTool(_Tool):
    name = 'sentient_clarify'
    description = ('Ask a specific device or temperature question when the current request lacks that detail. '
                   'For devices, provide two to five distinct real candidate entity IDs grounded in the request '
                   'or conversation. If you do not have those candidates, ask which device the user means in your '
                   'reply without calling this tool. '
                   'For temperature, use kind temperature. This stores no action plan and grants no permission. '
                   'Read the returned question and wait; do not call control tools on this turn.')
    parameters = vol.Schema({vol.Optional('kind', default='device'): vol.In(['device', 'temperature']),
                             vol.Optional('candidates', default=[]): [str]})

    async def async_call(self, hass, tool_input, llm_context):
        from .clarification import enabled, offer

        rt, session = _runtime(hass), current_session.get()
        if rt is None or session is None or not enabled(rt.options):
            return {'error': 'Specific clarification requires its Voice setting and Conversation sessions'}
        return await offer(hass, session, tool_input.tool_args.get('candidates', []), llm_context.context,
                           tool_input.tool_args.get('kind', 'device'))


class ControlTool(_Tool):
    acts = True
    name = 'sentient_control'
    description = ('Control explicit exposed devices. Use entity IDs from sentient_devices or the exact device ID supplied for this power command. '
                   'Never substitute another entity for an ambiguous request. For a scene-like request, '
                   'pass explicit light settings. To set a light effect, first look up the exact light in '
                   'sentient_devices. Use turn_on with one exact name from its effect_list as effect, '
                   'with no other settings. If the list or requested name is missing, explain the gap. '
                   'Media players can skip to the next or previous track (media_next_track, media_previous_track), pause, resume (media_play) or stop (media_pause, media_play, media_stop); report one as done only when the result says it was verified. '
                   'A script (turn_on) or automation (trigger) can be run only when the request itself names it plainly and on its own; the result says it started, never that it finished. '
                   'Sensitive actions return a confirmation question: '
                   'read it exactly and wait. This tool cannot confirm its own request. '
                   'When status is attempted, do not claim the device changed.')
    parameters = vol.Schema({vol.Required('actions'): [vol.Schema({
        vol.Required('entity_id'): str, vol.Required('action'): vol.In(sorted(set().union(*ACTIONS.values()))),
        vol.Optional('brightness_pct'): vol.All(vol.Coerce(float), vol.Range(min=1, max=100)),
        vol.Optional('color_temp_kelvin'): vol.Coerce(int),
        vol.Optional('rgb_color'): [vol.All(int, vol.Range(min=0, max=255))],
        vol.Optional('effect'): str,
        vol.Optional('temperature'): vol.Coerce(float),
    })]})

    async def async_call(self, hass, tool_input, llm_context):
        rt, session = _runtime(hass), current_session.get()
        if rt is None or session is None:
            return {'error': 'Use guarded control through the Sentient with backup agent'}
        from .focus import current_request, future_device_request

        if future_device_request(current_request.get() or SentientAPI._asked()):
            return {'error': 'This request is for a future time. Use the Schedules page for timed actions.'}
        return await rt.control.propose(session, tool_input.tool_args['actions'], llm_context.context)


class DevicesTool(_Tool):
    annotations = _read_only()
    name = 'sentient_devices'
    description = ('Find devices by name, entity ID or area. Use mode status with a specific query to read '
                   'Home Assistant states and sensor values, including diagnostic entities outside Assist exposure. '
                   'Use mode control to find exposed devices and the guarded actions available to them. '
                   'For an exposed light, effect_list gives the advertised effect names and effect gives the current report. '
                   'A status lookup grants no control. Unknown or unavailable readings are gaps in the report.')
    parameters = vol.Schema({vol.Optional('query', default=''): str,
                             vol.Optional('mode', default='control'): vol.In(['status', 'control'])})

    async def async_call(self, hass, tool_input, llm_context):
        from .presence import area_of
        from homeassistant.helpers import area_registry as ar
        from homeassistant.auth.permissions.const import POLICY_READ

        query = tool_input.tool_args.get('query', '').strip().casefold()
        status = tool_input.tool_args.get('mode') == 'status'
        if status and not query:
            return {'error': 'Name a device, entity, area or kind of reading to check'}
        user = await hass.auth.async_get_user(llm_context.context.user_id) if llm_context.context and llm_context.context.user_id else None
        if llm_context.context and llm_context.context.user_id and (user is None or not user.is_active):
            return {'error': 'User not authorised'}
        private = status and _household_private(hass, llm_context)
        areas = ar.async_get(hass)
        exact = hass.states.get(query)
        out = []
        for state in ([exact] if exact else hass.states.async_all()):
            exposed = _exposed(hass, state.entity_id)
            if status and not visible_for_monitoring(state, exposed, private=private):
                continue
            if not status and not exposed:
                continue
            if user and not user.permissions.check_entity(state.entity_id, POLICY_READ):
                continue
            area = areas.async_get_area(area_of(hass, state.entity_id) or '')
            name = area.name if area else ''
            searchable = f'{state.entity_id.replace("_", " ")} {state.name} {name}'.casefold()
            if query and not exact and query.replace('_', ' ') not in searchable:
                continue
            row = describe_state(hass, state.entity_id)
            keys = ('temperature', 'min_temp', 'max_temp', 'device_class', 'brightness', 'color_mode',
                    'color_temp_kelvin', 'rgb_color', 'min_color_temp_kelvin', 'max_color_temp_kelvin')
            if status:
                keys += ('unit_of_measurement', 'current_temperature', 'current_humidity', 'hvac_action',
                         'battery_level', 'percentage', 'volume_level')
            row.update(area=name, actions=[] if status else sorted(ACTIONS.get(state.domain, [])),
                       attributes={k: state.attributes[k] for k in keys if k in state.attributes})
            if exposed and state.domain == 'light' and state.state not in ('unknown', 'unavailable'):
                if effects := advertised_effects(state):
                    row['attributes']['effect_list'] = effects
                if 'effect' in state.attributes:
                    row['attributes']['effect'] = state.attributes['effect']
            if status:
                row['assist_exposed'] = exposed
            out.append(row)
            if len(out) >= 60:
                return {'devices': out, 'truncated': True, 'note': 'Narrow the query to find more devices'}
        return {'devices': out}


class IncidentsTool(_Tool):
    annotations = _read_only()
    name = 'sentient_incidents'
    description = ('Read grouped security evidence and coverage for a question about a route or incident. '
                   'Use observed timestamps and explain gaps. Report present availability separately. '
                   'Nearby timestamps are a possible link; keep the route and identity unconfirmed. '
                   'It holds the last 7 days, newest first: for "the last incident" give the newest one with its day, '
                   'not only today\'s.')

    parameters = vol.Schema({vol.Optional('query', default=''): str})

    async def async_call(self, hass, tool_input, llm_context):
        from homeassistant.util import dt as dt_util

        from .incidents import linked_incident_evidence
        from .security_coverage import describe_coverage, readable_evidence
        from .security_voice import _event_private

        rt = _runtime(hass)
        if not rt:
            return {'error': 'Not loaded'}
        incidents = rt.incidents
        if not incidents.enabled or _event_private(rt, llm_context):
            return {'incidents': []}
        options = rt.options
        stamp = rt.security_events.stamp()
        incidents._prune()
        query = tool_input.tool_args.get('query', '').lower().strip()
        reports, readable_rows = [], []
        for item in list(incidents.items):
            evidence = await readable_evidence(hass, llm_context, item['evidence'])
            if not evidence or (query and not any(query in f"{row['source']} {row['text']}".lower() for row in evidence)):
                continue
            from .incident_reasoning import assess_incident

            report = {'id': item['id'], 'start': evidence[0]['time'], 'end': evidence[-1]['time'],
                      'sources': list(dict.fromkeys(row['source'] for row in evidence)),
                      'link': item['link'],
                      # Assess only the evidence authorised for this voice request.
                      'assessment': assess_incident({'evidence': evidence})}
            # the stage the house is told: the cognitive core's when it has earned it, else the usual rules'
            stage_item = {'alert_level': item.get('alert_level'), 'end': item.get('end'),
                          'sources': report['sources'], 'evidence': evidence}
            report['stage'], _, report['stage_decided_by'], _ = incidents.stage_for(stage_item, report['assessment'])
            coverage = await describe_coverage(hass, options, llm_context, evidence)
            if coverage:
                report['coverage'] = coverage
            reports.append(report)
            readable_rows.append(evidence)
            if len(reports) == 8:
                break
        if stamp != rt.security_events.stamp() or not incidents.enabled or _event_private(rt, llm_context):
            return {'error': 'Security context changed; ask again'}
        # Resolve links only after the final awaited permission/coverage reads, not an earlier snapshot
        # of the detector index. An expired or unrelated clip ID is not evidence the model may look up.
        clipwatch = incidents.clipwatch
        unbound = clipwatch.legacy_unbound_incident_keys() if clipwatch is not None else set()
        for report, rows in zip(reports, readable_rows):
            start = dt_util.parse_datetime(rows[0]['time'])
            report['evidence'] = [dict(row, seconds_from_first_observation=round(
                (dt_util.parse_datetime(row['time']) - start).total_seconds(), 1))
                for row, _ in linked_incident_evidence(rt.security_events, rows, unbound)]
        return {'incidents': reports}


# Read-only investigation tools should remain available on guarded agents. This does
# not grant additional device-control authority: the same tool implementations and
# their existing exposure, user-permission and guest checks are used.
GUARDED_READ_ONLY = {
    # Each of these has explicit entity-visibility and household-privacy checks.
    'sentient_history', 'sentient_root_cause', 'sentient_camera_activity', 'sentient_batteries', 'sentient_devices',
    'sentient_evidence', 'sentient_calendar', 'sentient_calendar_clashes',
    'sentient_review_automation', 'sentient_personal_memory',
}


class GuardedAPI(SentientAPI):
    def __init__(self, hass):
        llm.API.__init__(self, hass=hass, id=GUARDED_API, name='Sentient guarded')

    async def async_get_api_instance(self, llm_context):
        instance = await super().async_get_api_instance(llm_context)
        instance.api = self
        instance.tools = [t for t in instance.tools if t.name in SAFE_TOOLS or t.name in GUARDED_READ_ONLY or isinstance(t, (SessionTool, IncidentsTool, ClarifyTool))]
        from .focus import current_request, future_device_request

        instance.tools.append(ControlTool())
        if future_device_request(current_request.get() or self._asked()):
            instance.api_prompt += ("\nGuarded control cannot schedule future device changes. Direct the user to the "
                                    "Schedules page. Do not act now or create a spoken reminder.")
        else:
            instance.api_prompt += ('\nGuarded control: use sentient_devices to resolve exact exposed entities, then '
                                    'sentient_control. An exact device ID supplied by Sentient for this power command can be used directly.')
        instance.api_prompt += (' No scripts, scenes, alarms or arbitrary service execution. '
                                'Ask before guessing a device. Pending actions need a separate user reply; '
                                'you cannot confirm them yourself. Undo is handled directly when the user says undo that. '
                                'A reported target state is verification of the report, not independent physical proof.')
        return instance
