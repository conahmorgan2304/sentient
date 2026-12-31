"""Explicit, scoped voice actions. The model can propose; only a subsequent user turn confirms."""
from __future__ import annotations

import asyncio
import logging
import math
from copy import deepcopy
from datetime import timedelta

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import CONF_VOICE_SCRIPTS, CONF_VOICE_UNLOCK
from .sessions import CONF_UNDO
from .voice_locale import slovak, slovak_question

_LOGGER = logging.getLogger(__name__)

CONF_RECHECK = "recheck_unconfirmed"  # look again at device changes that hadn't reported back yet
RECHECK_AFTER = 20  # seconds

# No service strings, scripts, scenes, templates, area targets or arbitrary service data.
ACTIONS = {
    'light': {'turn_on', 'turn_off'}, 'switch': {'turn_on', 'turn_off'},
    'fan': {'turn_on', 'turn_off'}, 'lock': {'lock', 'unlock'},
    'cover': {'open_cover', 'close_cover', 'stop_cover'},
    'climate': {'set_temperature', 'turn_off'}, 'vacuum': {'start', 'stop', 'return_to_base'},
    'media_player': {'media_next_track', 'media_previous_track', 'media_pause', 'media_play', 'media_stop'},
    # Only when switched on in settings, only for one exposed entity the person named plainly (see validate).
    'script': {'turn_on'}, 'automation': {'trigger'},
}
RUN_DOMAINS = ('script', 'automation')
RUN_WAIT = 3  # seconds a script or automation gets to report that it started
# MediaPlayerEntityFeature PREVIOUS_TRACK, NEXT_TRACK, PAUSE, STOP and PLAY: a player must say it can do something
# before it is asked to.
TRACK_FEATURES = {'media_previous_track': 16, 'media_next_track': 32, 'media_pause': 1, 'media_stop': 4096,
                  'media_play': 16384}
TRACK_STATES = ('playing', 'paused', 'buffering')
# The state a player must be in to be asked, and the states that count as it having done what it was asked.
PLAYBACK_FROM = {'media_pause': ('playing', 'buffering'), 'media_play': ('paused',), 'media_stop': TRACK_STATES}
PLAYBACK_AFTER = {'media_pause': ('paused',), 'media_play': ('playing', 'buffering'),
                  'media_stop': ('idle', 'off', 'standby')}
# What identifies the track a player is on. A different value after a skip is the player's own report that it moved.
TRACK_ATTRIBUTES = ('media_content_id', 'media_title', 'media_artist', 'media_album_name', 'media_track')
TRACK_WAIT = 3  # seconds a player gets to report its new track
LIGHT_ATTRS = ('brightness', 'color_mode', 'color_temp_kelvin', 'rgb_color', 'rgbw_color', 'rgbww_color', 'hs_color', 'xy_color')


def advertised_effects(state):
    """Return the usable names from this light's current Home Assistant report."""
    effects = state.attributes.get('effect_list')
    if not isinstance(effects, (list, tuple)):
        return []
    return [name for name in effects if isinstance(name, str) and name.strip()]


def snapshot(state):
    keys = (*LIGHT_ATTRS, 'effect') if state.domain == 'light' else LIGHT_ATTRS
    return {'state': state.state, 'attributes': {k: deepcopy(state.attributes[k]) for k in keys if k in state.attributes},
            'updated': state.last_updated.isoformat()}


def target_reached(state, action, *, exact_brightness=False):
    if state is None or state.state in ('unavailable', 'unknown'):
        return False
    op = action['action']
    wanted = {'turn_on': 'on', 'turn_off': 'off', 'lock': 'locked', 'unlock': 'unlocked',
              'open_cover': 'open', 'close_cover': 'closed', 'start': 'cleaning', 'return_to_base': 'docked'}.get(op)
    if op == 'set_temperature':
        return state.attributes.get('temperature') == action['temperature']
    if wanted is None or state.state != wanted:
        return False
    if 'effect' in action and state.attributes.get('effect') != action['effect']:
        return False
    if 'brightness_pct' in action:
        try:
            brightness = float(state.attributes.get('brightness'))
            percent = float(action['brightness_pct'])
            if not math.isfinite(brightness):
                return False
            if exact_brightness:
                # Match Home Assistant's conversion from a percentage to a native brightness step.
                if brightness != round(255 * percent / 100):
                    return False
            elif abs(brightness - percent * 2.55) > 2:
                return False
        except (TypeError, ValueError):
            return False
    if 'color_temp_kelvin' in action and state.attributes.get('color_temp_kelvin') != action['color_temp_kelvin']:
        return False
    if 'rgb_color' in action:
        rgb = state.attributes.get('rgb_color')
        if not isinstance(rgb, (tuple, list)) or list(rgb) != action['rgb_color']:
            return False
    return True


class Control:
    def __init__(self, hass, options, timeline):
        self.hass, self.options, self.timeline = hass, options, timeline
        self._lock = asyncio.Lock()
        self._rechecks = {}
        self.recovery_records = {}
        self.recovery_generation = 0
        self.recovery_turns = {}
        self.recovery_serial = 0
        self.on_result = None
        self.cognitive = None  # attached by runtime; shadow only, never authorises service calls

    def clear_recovery(self):
        for cancel in self._rechecks:
            cancel()
        self._rechecks.clear()
        self.recovery_generation += 1
        self.recovery_records.clear()
        self.recovery_turns.clear()

    def invalidate_recovery(self, owner):
        self.recovery_serial += 1
        self.recovery_turns[owner] = self.recovery_serial
        self.recovery_records.pop(owner, None)
        while len(self.recovery_turns) > 100:
            self.recovery_turns.pop(next(iter(self.recovery_turns)))

    async def validate(self, actions, context):
        if not isinstance(actions, list) or not 1 <= len(actions) <= 20:
            raise ValueError('Choose between one and twenty explicit device actions')
        user = None
        if context and context.user_id:
            user = await self.hass.auth.async_get_user(context.user_id)
            if user is None or not user.is_active:
                raise ValueError('The user is not authorised')
        seen = set()
        for action in actions:
            if not isinstance(action, dict) or set(action) - {'entity_id', 'action', 'brightness_pct', 'color_temp_kelvin', 'rgb_color', 'temperature', 'effect'}:
                raise ValueError('Unsupported action fields')
            eid, op = action.get('entity_id', ''), action.get('action')
            if not isinstance(eid, str) or eid in seen:
                raise ValueError('Each device must appear exactly once')
            seen.add(eid)
            domain = eid.split('.')[0]
            if op not in ACTIONS.get(domain, set()):
                raise ValueError('That device action is not supported by guarded control')
            if op == 'unlock' and not self.options.get(CONF_VOICE_UNLOCK):
                raise ValueError('Unlocking by voice is switched off in Sentient settings')
            state = self.hass.states.get(eid)
            if state is None or state.state in ('unknown', 'unavailable'):
                raise ValueError(f'{eid} has no reliable current state')
            if not async_should_expose(self.hass, 'conversation', eid):
                raise ValueError(f'{eid} is not exposed to Assist')
            from .never import blocked
            if blocked(self.hass, eid):
                raise ValueError(f'{state.name} is on the never-touch list, so it has to be changed by hand')
            if user and not user.permissions.check_entity(eid, POLICY_CONTROL):
                raise ValueError(f'No permission to control {eid}')
            if domain in RUN_DOMAINS:
                if not self.options.get(CONF_VOICE_SCRIPTS):
                    raise ValueError('Running scripts and automations by voice is switched off in Sentient settings')
                from .focus import current_request
                from .voice_actions import runnable_request

                # What the script or automation does is not checked here, so the person's own words must name it.
                if len(actions) != 1 or not runnable_request(self.hass, current_request.get(), eid):
                    raise ValueError('Run a script or automation only when asked for it by name, on its own')
                if domain == 'automation' and state.state != 'on':
                    raise ValueError(f'{state.name} is switched off')
            if not self.hass.services.has_service(domain, op):
                raise ValueError(f'{domain}.{op} is unavailable')
            extra = set(action) - {'entity_id', 'action'}
            if extra and not (domain == 'light' and op == 'turn_on' or domain == 'climate' and op == 'set_temperature'):
                raise ValueError('Settings do not apply to that action')
            if domain == 'light':
                if 'effect' in action:
                    if extra != {'effect'}:
                        raise ValueError('Request a light effect on its own')
                    effects = advertised_effects(state)
                    if not effects:
                        raise ValueError(f'{state.name} has no usable effect list in Home Assistant')
                    if not isinstance(action['effect'], str) or action['effect'] not in effects:
                        raise ValueError(f'Use an exact effect name advertised by {state.name}')
                if 'temperature' in action or sum(k in action for k in ('rgb_color', 'color_temp_kelvin')) > 1:
                    raise ValueError('Choose one supported light colour setting')
                if 'brightness_pct' in action and not 1 <= float(action['brightness_pct']) <= 100:
                    raise ValueError('Brightness must be between 1 and 100')
                if 'rgb_color' in action and (not isinstance(action['rgb_color'], list) or len(action['rgb_color']) != 3 or
                                             any(type(v) is not int or not 0 <= v <= 255 for v in action['rgb_color'])):
                    raise ValueError('RGB needs three values between 0 and 255')
                if 'color_temp_kelvin' in action and not float(state.attributes.get('min_color_temp_kelvin', 1000)) <= float(action['color_temp_kelvin']) <= float(state.attributes.get('max_color_temp_kelvin', 10000)):
                    raise ValueError('Colour temperature is outside the light limits')
            if domain == 'media_player':
                if state.state not in PLAYBACK_FROM.get(op, TRACK_STATES):
                    raise ValueError(f'{state.name} is not {"paused" if op == "media_play" else "playing anything"}')
                if not int(state.attributes.get('supported_features') or 0) & TRACK_FEATURES[op]:
                    raise ValueError(f'{state.name} cannot do that')
            if domain == 'climate' and op == 'set_temperature':
                if extra != {'temperature'}:
                    raise ValueError('Supply only a temperature for heating')
                temp = float(action['temperature'])
                if not float(state.attributes.get('min_temp', 5)) <= temp <= float(state.attributes.get('max_temp', 35)):
                    raise ValueError('Temperature is outside the thermostat limits')

    def needs_confirmation(self, actions):
        from .ask_label import labelled

        marked = labelled(self.hass, getattr(self, "options", None) or {})
        if any(a['entity_id'] in marked for a in actions):
            return True  # labelled "ask first" in Home Assistant
        for a in actions:
            domain = a['entity_id'].split('.')[0]
            st = self.hass.states.get(a['entity_id'])
            if domain == 'lock':
                return True
            if domain == 'cover' and a['action'] != 'stop_cover':
                return True
            if domain in ('switch', 'vacuum') and a['action'] in ('turn_on', 'start'):
                return True
            if a['action'] == 'set_temperature':
                prior = st.attributes.get('temperature')
                fahrenheit = self.hass.config.units.temperature_unit == '°F'
                ceiling, delta = (71.6, 3.6) if fahrenheit else (22, 2)
                try:
                    prior = float(prior)
                except (TypeError, ValueError):
                    return True
                if not math.isfinite(prior) or float(a['temperature']) > ceiling or float(a['temperature']) - prior > delta:
                    return True
        return False

    def summary(self, actions):
        parts = []
        for a in actions:
            state = self.hass.states.get(a['entity_id'])
            text = f"{a['action'].replace('_', ' ')} {state.name if state else a['entity_id']}"
            for key, unit in (('temperature', 'degrees'), ('brightness_pct', '%'), ('color_temp_kelvin', 'kelvin'), ('rgb_color', 'RGB')):
                if key in a:
                    text += f" to {a[key]} {unit}"
            if 'effect' in a:
                text += f" with the {a['effect']} effect"
            parts.append(text)
        return '; '.join(parts)

    def _spoken_name(self, entity_id):
        state = self.hass.states.get(entity_id)
        return state.name if state else entity_id

    def correction_notice(self, session):
        prior = (session.correction or {}).get('previous_action') or {}
        if not prior.get('actions'):
            return ''
        labels = {'verified': 'requested state reported', 'attempted': 'request sent, result unverified',
                  'failed': 'request failed'}
        reports = []
        for row in prior['actions']:
            state = self.hass.states.get(row['entity_id'])
            reports.append(f"{state.name if state else row['entity_id']}: {labels.get(row['status'], row['status'])}")
        text = f"My previous request was {prior.get('summary', 'a device change')}. Device reports: {'; '.join(reports)}. "
        if session.undo and self.options.get(CONF_UNDO):
            text += "You can say undo that first; lights changed since then will be skipped. "
        else:
            text += "I have not restored the earlier devices. "
        return text

    async def propose(self, session, actions, context, *, before_dispatch=None):
        if session.clarification:
            return {'error': 'Choose a device or value before proposing an action'}
        if not session.authorised or not session.running or session.closed:
            return {'error': 'Use the guarded API through the Sentient with backup voice agent'}
        try:
            await self.validate(actions, context)
        except (ValueError, TypeError) as err:
            return {'error': str(err)}
        if session.clarification:
            return {'error': 'Choose a device or value before proposing an action'}
        if session.pending:
            return {'error': 'Answer or cancel the pending action before requesting another'}
        if before_dispatch is not None and not before_dispatch():
            return {'error': 'The request is no longer authorised'}
        from .plan_review import review_plan

        # Separate planning from authorisation: validate above, then audit the
        # bounded action sequence before the existing confirmation/execution.
        review = review_plan(actions, validated=True)
        if review.status != 'reviewed':
            return {'error': 'Plan review blocked: ' + ', '.join(review.reasons)}
        actions = deepcopy(actions)
        session.entities = [a['entity_id'] for a in actions]
        prior = (session.correction or {}).get('previous_action') or {}
        correction_after_action = bool(prior.get('actions'))
        if review.requires_confirmation or self.needs_confirmation(actions) or correction_after_action:
            session.pending = {'actions': actions, 'turn': session.turn,
                               'expires': dt_util.utcnow() + timedelta(seconds=60),
                               'before': {a['entity_id']: snapshot(self.hass.states.get(a['entity_id'])) for a in actions},
                               'summary': self.summary(actions)}
            asking = (slovak_question(actions, self._spoken_name) if slovak(session.language)
                      else f"Shall I {session.pending['summary']}?")
            session.question = self.correction_notice(session) + asking
            session.pending['question'] = session.question
            return {'status': 'awaiting_confirmation', 'question': session.question,
                    'instruction': 'Read this question exactly. Do not claim the action happened.'}
        return await self.execute(session, actions, context, before_dispatch=before_dispatch)

    async def confirm(self, session, context, *, before_dispatch=None):
        pending, session.pending = session.pending, None  # consume before awaiting; never execute twice
        recovery_stamp = (self.recovery_generation, self.recovery_turns.get(session.owner))
        if not pending or pending['turn'] >= session.turn or pending['expires'] < dt_util.utcnow():
            return {'error': 'That confirmation has expired; please ask again'}
        if not session.authorised or session.closed:
            return {'error': 'Guarded control is not active'}
        async with self._lock:
            if pending['expires'] < dt_util.utcnow():
                return {'error': 'That confirmation expired while waiting; please ask again'}
            try:
                await self.validate(pending['actions'], context)
            except (ValueError, TypeError) as err:
                return {'error': str(err)}
            if pending['expires'] < dt_util.utcnow():
                return {'error': 'That confirmation expired while checking permissions; please ask again'}
            if session.closed or not session.authorised or not session.running:
                return {'error': 'Guarded control is no longer active'}
            for eid, before in pending['before'].items():
                if snapshot(self.hass.states.get(eid)) != before:
                    return {'error': 'A device changed while waiting; please ask again'}
            return await self._execute(session, pending['actions'], context, expected=pending['before'],
                                       recovery_stamp=recovery_stamp, deadline=pending['expires'], before_dispatch=before_dispatch)

    async def execute(self, session, actions, context, *, before_dispatch=None):
        recovery_stamp = (self.recovery_generation, self.recovery_turns.get(session.owner))
        async with self._lock:
            return await self._execute(session, actions, context, recovery_stamp=recovery_stamp, before_dispatch=before_dispatch)

    async def _execute(self, session, actions, context, expected=None, recovery_stamp=None, deadline=None, before_dispatch=None):
        from .voice_timing import measure

        generation, request_token = recovery_stamp or (self.recovery_generation, self.recovery_turns.get(session.owner))
        batch_turn = (session.id, session.turn, request_token)
        session.recovery_record = None
        result = None
        try:
            with measure("guarded_actions"):
                result = await self._execute_timed(session, actions, context, expected, deadline, before_dispatch=before_dispatch)
            if self.on_result and not session.closed and not result.get("already_pending"):
                self.on_result(session, actions, result, context)
            return result
        finally:
            record = session.recovery_record
            session.recovery_record = None
            if record and generation == self.recovery_generation and self.recovery_turns.get(session.owner) == request_token and not session.closed and self.options.get('action_recovery'):
                outcomes = {row['entity_id']: row for row in (result or {}).get('actions', [])}
                for row in record['rows']:
                    outcome = outcomes.get(row['action']['entity_id'])
                    row['status'] = outcome['status'] if outcome else ('attempted' if row['dispatched'] else 'not_started')
                previous = self.recovery_records.get(session.owner)
                if previous and previous.get('batch_turn') == batch_turn:
                    # Keep earlier dispatch evidence, even when a later batch targets the same device.
                    record['rows'] = (previous['rows'] + record['rows'])[-40:]
                record['batch_turn'] = batch_turn
                if result is not None:
                    result['recovery_outcomes'] = [
                        {'entity_id': r['action']['entity_id'], 'status': r['status'], 'dispatched': r['dispatched'],
                         'accepted': outcomes.get(r['action']['entity_id'], {}).get('accepted')}
                        for r in record['rows']]
                self.recovery_records[session.owner] = record
                while len(self.recovery_records) > 20:
                    self.recovery_records.pop(next(iter(self.recovery_records)))

    async def _execute_timed(self, session, actions, context, expected=None, deadline=None, *, before_dispatch=None):
        try:
            await self.validate(actions, context)
        except (ValueError, TypeError) as err:
            return {'error': str(err)}
        from .voice_id import current_speaker, name_of

        scope = (session.owner if any(session.owner) else session.id, name_of(current_speaker.get()))
        requested = {action['entity_id']: action for action in actions}
        for previous, owner, wanted, result in self._rechecks.values():
            if (owner == scope and requested == wanted and previous.last_action is result and not previous.forgotten
                    and any(row.get('accepted') is False for row in result['actions'])):
                return {**result, 'already_pending': True, 'instruction': 'The earlier request is still being checked. No second request was sent.'}
        if self.options.get('action_recovery') and self.options.get('conversation_sessions') and any(session.owner):
            session.recovery_record = {'expires': dt_util.utcnow() + timedelta(minutes=2),
                                      'rows': [{'action': deepcopy(a), 'status': 'not_started', 'dispatched': False} for a in actions]}
        if session.undo_turn != session.turn:
            session.undo = []
            session.undo_turn = session.turn
        outcomes = []
        light_service_error = False
        for index, a in enumerate(actions):
            dispatched = False
            eid = a['entity_id']
            domain = eid.split('.')[0]
            data = {k: v for k, v in a.items() if k not in ('entity_id', 'action')}
            try:
                # Earlier calls can yield for seconds: recheck each target immediately before dispatch.
                await self.validate([a], context)
                if deadline is not None and deadline < dt_util.utcnow():
                    outcomes.append({'entity_id': eid, 'status': 'skipped', 'reason': 'confirmation expired before dispatch'})
                    break
                if session.closed or session.clarification or not session.authorised or not session.running:
                    outcomes.append({'entity_id': eid, 'status': 'skipped', 'reason': 'conversation no longer authorised'})
                    break
                if before_dispatch is not None and not before_dispatch():
                    outcomes.append({'entity_id': eid, 'status': 'skipped', 'reason': 'request no longer authorised'})
                    break
                prior_state = self.hass.states.get(eid)
                before = snapshot(prior_state)
                if expected is not None and before != expected[eid]:
                    outcomes.append({'entity_id': eid, 'status': 'skipped', 'reason': 'device changed since confirmation'})
                    break
                for cancel, (_, _, wanted, _) in list(self._rechecks.items()):
                    if eid in wanted and wanted[eid] != a:
                        self._rechecks.pop(cancel)
                        cancel()
                dispatched = True
                if session.recovery_record:
                    session.recovery_record['rows'][index]['dispatched'] = True
                receipt = {}
                state, status, light_service_error = await self._call_and_readback(a, data, prior_state, context, receipt=receipt)
                outcome = {'entity_id': eid, 'status': status}
                if light_service_error and status != 'verified':
                    outcome.update(dispatched=dispatched, service_error=True,
                                   reason='The light change could not be confirmed after a service error' if status == 'attempted'
                                   else 'The light service failed and the requested change was not confirmed')
                outcomes.append(outcome)
                if status == 'verified' and receipt and self.options.get(CONF_UNDO):
                    previous = next((r for r in session.undo if r['entity_id'] == eid), None)
                    effect_requested = 'effect' in a
                    if previous and self._undo_current(previous, prior_state) and previous['source'] == receipt['source']:
                        before = previous['before']
                        effect_requested = effect_requested or previous.get('effect_requested', False)
                    session.undo = [r for r in session.undo if r['entity_id'] != eid]
                    session.undo.append({'entity_id': eid, 'before': before, 'after': snapshot(state), **receipt,
                                         'effect_requested': effect_requested,
                                         'expires': dt_util.utcnow() + timedelta(minutes=5)})
                if light_service_error:
                    break  # preserve the batch stop even when this one light reported the change
            except TimeoutError:
                outcomes.append({'entity_id': eid, 'status': 'attempted', 'dispatched': dispatched, 'accepted': False,
                                 'reason': 'service deadline elapsed; delivery is unconfirmed'})
                break
            except (HomeAssistantError, ValueError, TypeError) as err:
                outcomes.append({'entity_id': eid, 'status': 'failed', 'reason': str(err), 'dispatched': dispatched})
                break  # never replay a partly completed batch
        if self.options.get('action_recovery') or light_service_error:
            seen = {row['entity_id'] for row in outcomes}
            outcomes.extend({'entity_id': a['entity_id'], 'status': 'not_started', 'reason': 'batch stopped before dispatch'} for a in actions if a['entity_id'] not in seen)
        from .outcome_review import evaluate_outcomes

        result = {'actions': outcomes, 'recorded_at': dt_util.utcnow().isoformat(),
                  'summary': self.summary(actions),
                  'assessment': evaluate_outcomes(outcomes),
                  'note': 'Verified means the device reported the requested state.'}
        if light_service_error and result['assessment']['state'] != 'reported_complete':
            result['instruction'] = 'Report these outcomes. Do not repeat a dispatched light request.'
        if self.cognitive is not None and self.options.get('cognitive_shadow') and self.options.get('security_incidents'):
            result['cognitive_shadow'] = self.cognitive.outcome(result)
        session.last_action = result
        self.timeline.add('voice', result['summary'], str(outcomes),
                          evidence='verified' if outcomes and all(o['status'] == 'verified' for o in outcomes) else 'attempted')
        if self.options.get(CONF_RECHECK, True) and any(o['status'] == 'attempted' and not o.get('service_error') for o in outcomes):
            self._recheck_later(session, scope, actions, result)
        return result

    @staticmethod
    def _reported_light(state):
        return (state is not None and state.state in ('on', 'off') and not state.attributes.get('restored')
                and not state.attributes.get('assumed_state'))

    def _light_source(self, eid):
        entry = er.async_get(self.hass).async_get(eid)
        return (entry.id, entry.platform, entry.unique_id, entry.config_entry_id, entry.device_id) if entry else None

    def _undo_current(self, record, state):
        return (self._reported_light(state) and record.get('after_state') is state
                and self._light_source(record['entity_id']) == record.get('source')
                and snapshot(state) == record['after'])

    async def _call_and_readback(self, action, data, before, context, *, receipt=None):
        """Call once, then allow state propagation briefly."""
        eid, op = action['entity_id'], action['action']
        domain = before.domain
        service_context = context or Context()
        if domain == 'light' and context is not None:
            # Preserve the user and turn lineage, but distinguish this dispatch from other calls in the turn.
            service_context = Context(user_id=context.user_id, parent_id=context.id)
        started = False
        report = None
        if domain == 'media_player':
            return await self._call_media_change(eid, op, before, service_context)
        if domain in RUN_DOMAINS:
            return await self._call_run(eid, op, before, service_context)

        # Undo can restore only a change proven to belong to this dispatch.
        # The ordinary result still reports what the device says now.
        source = self._light_source(eid) if domain == 'light' else None
        undo_chain = before if domain == 'light' and self._reported_light(before) else None

        @callback
        def observe_dispatch(event):
            nonlocal started
            if event.context.id == service_context.id:
                started = True

        @callback
        def observe_light_change(event):
            nonlocal report, undo_chain
            old, new = event.data['old_state'], event.data['new_state']
            if (undo_chain is not None and old is undo_chain and self._reported_light(new)
                    and new.context.id == service_context.id and new.last_updated > before.last_updated):
                undo_chain = new
            else:
                undo_chain = None  # another writer or gap broke the original observation chain
            # A metadata update can carry the service context even when an unrelated change reached the target.
            if (new is not None and old is not None and old.state not in ('unknown', 'unavailable')
                    and new.context.id == service_context.id and new.last_updated > before.last_updated
                    and (report is old or not target_reached(old, action, exact_brightness=True))
                    and target_reached(new, action, exact_brightness=True)):
                report = new
            else:
                report = None

        unlisten = []
        if domain == 'light':
            # The registry emits this event after its schema checks and before invoking the handler.
            unlisten.append(self.hass.bus.async_listen(EVENT_CALL_SERVICE, observe_dispatch))
            if not target_reached(before, action, exact_brightness=True):
                unlisten.append(async_track_state_change_event(self.hass, eid, observe_light_change))
        service_error = False
        try:
            try:
                async with asyncio.timeout(10):
                    await self.hass.services.async_call(domain, op, {'entity_id': eid, **data}, blocking=True,
                                                        context=service_context)
            except Exception as err:
                if domain != 'light' or isinstance(err, TimeoutError):
                    raise
                service_error = True
                _LOGGER.debug('Guarded light service %s raised an exception', op, exc_info=True)
                if not started or isinstance(err, (ServiceValidationError, Unauthorized)):
                    return None, 'failed', service_error
            else:
                # Advisory only: a later motion/auto-off intent may oppose this request.
                if (intents := getattr(self, 'intents', None)) is not None:
                    intents.observe(eid, op, 'guarded_voice')
            if receipt is not None and domain == 'light':
                # HA may queue state listeners until the current service handler
                # yields. Let those notifications arrive before taking a receipt.
                await asyncio.sleep(0)
            for poll in range(11):
                state = self.hass.states.get(eid)
                matches = target_reached(state, action, exact_brightness=service_error)
                if matches and (not service_error or state is report):
                    if (receipt is not None and domain == 'light' and state is undo_chain and state is not before
                            and not target_reached(before, action, exact_brightness=True)
                            and source == self._light_source(eid)):
                        receipt.update(after_state=state, source=source)
                    return state, 'verified', service_error
                if poll < 10:
                    await asyncio.sleep(0.1)
            return state, 'attempted' if matches or not service_error else 'failed', service_error
        finally:
            for remove_listener in unlisten:
                remove_listener()

    async def _call_media_change(self, eid, op, before, service_context):
        """Call once. Verified only when the player itself then reports a different track (a skip) or the new
        state (pause, resume or stop)."""
        was = tuple(before.attributes.get(key) for key in TRACK_ATTRIBUTES)
        async with asyncio.timeout(10):
            await self.hass.services.async_call('media_player', op, {'entity_id': eid}, blocking=True,
                                                context=service_context)
        if (intents := getattr(self, 'intents', None)) is not None:
            intents.observe(eid, op, 'guarded_voice')
        state = self.hass.states.get(eid)
        for poll in range(TRACK_WAIT * 10 + 1):
            state = self.hass.states.get(eid)
            if state is not None and (state.state in PLAYBACK_AFTER[op] if op in PLAYBACK_AFTER else (
                    state.state in TRACK_STATES and tuple(state.attributes.get(key) for key in TRACK_ATTRIBUTES) != was)):
                return state, 'verified', False
            if poll < TRACK_WAIT * 10:
                await asyncio.sleep(0.1)
        return state, 'attempted', False

    async def _call_run(self, eid, op, before, service_context):
        """Start once and never wait for the run to finish. Verified only when the entity itself then reports a new
        last_triggered, which says it started and nothing about whether it worked."""
        was = before.attributes.get('last_triggered')
        await self.hass.services.async_call(before.domain, op, {'entity_id': eid}, blocking=False,
                                            context=service_context)
        state = self.hass.states.get(eid)
        for poll in range(RUN_WAIT * 10 + 1):
            state = self.hass.states.get(eid)
            if state is not None and state.attributes.get('last_triggered') != was:
                return state, 'verified', False
            if poll < RUN_WAIT * 10:
                await asyncio.sleep(0.1)
        return state, 'attempted', False

    def _recheck_later(self, session, scope, actions, result):
        """A slow device (a garage door, a cloud plug) often reports after the reply: look once more, then update the
        record so "did that work?" is answered from what the device says now. Nothing is sent again."""
        from homeassistant.helpers.event import async_call_later

        wanted = {a['entity_id']: a for a in actions}

        def _look(_now):
            if self._rechecks.pop(cancel, None) is None:
                return
            if session.forgotten or session.last_action is not result:
                return
            changed = []
            for row in result['actions']:
                if row['status'] != 'attempted' or row.get('service_error') or row['entity_id'] not in wanted:
                    continue
                if target_reached(self.hass.states.get(row['entity_id']), wanted[row['entity_id']]):
                    row['status'], row['verified_later'] = 'verified', True
                    changed.append(row['entity_id'])
                else:
                    row['reason'] = f'still not reported {RECHECK_AFTER} seconds later'
            from .outcome_review import evaluate_outcomes

            result['assessment'] = evaluate_outcomes(result['actions'])
            if self.cognitive is not None and self.options.get('cognitive_shadow') and self.options.get('security_incidents'):
                result['cognitive_shadow'] = self.cognitive.outcome(result)
            result['rechecked_at'] = dt_util.utcnow().isoformat()
            if changed:
                from .cognitive import decision

                self.timeline.add('voice', f"Confirmed later: {result['summary']}", ', '.join(changed), evidence='verified',
                                  decision=decision('recheck', evidence=[f'{e} reported the requested state' for e in changed],
                                                    gaps=[], choice='record updated; nothing sent again',
                                                    reasons=['late_report']))

        if len(self._rechecks) >= 20:
            oldest = next(iter(self._rechecks))
            self._rechecks.pop(oldest)
            oldest()
        cancel = async_call_later(self.hass, RECHECK_AFTER, _look)
        self._rechecks[cancel] = (session, scope, wanted, result)

    async def undo(self, session, context):
        if not session.authorised or session.closed or not self.options.get(CONF_UNDO):
            return {'error': 'Undo is not enabled for guarded control'}
        async with self._lock:
            records, session.undo = session.undo, []
            if not records:
                return {'error': 'There is no recent verified light action to undo'}
            outcomes = []
            for record in records:
                eid = record['entity_id']
                state = self.hass.states.get(eid)
                if record['expires'] < dt_util.utcnow() or not self._undo_current(record, state):
                    outcomes.append({'entity_id': eid, 'status': 'skipped', 'reason': 'expired or changed since the action'})
                    continue
                before = record['before']
                op = 'turn_on' if before['state'] == 'on' else 'turn_off'
                attrs = before['attributes']
                action = {'entity_id': eid, 'action': op}
                data = {'entity_id': eid}
                if op == 'turn_on':
                    effect = attrs.get('effect')
                    if record.get('effect_requested') or effect != record['after']['attributes'].get('effect'):
                        if not effect:
                            outcomes.append({'entity_id': eid, 'status': 'skipped',
                                             'reason': 'the previous state has no reported effect to restore'})
                            continue
                        action['effect'] = data['effect'] = effect
                    else:
                        if 'brightness' in attrs:
                            data['brightness'] = attrs['brightness']
                        mode = attrs.get('color_mode')
                        key = 'color_temp_kelvin' if mode == 'color_temp' else f'{mode}_color'
                        if key in attrs:
                            data[key] = attrs[key]
                try:
                    await self.validate([action], context)
                    # Permission checks can yield; never restore over a manual change during that wait.
                    state = self.hass.states.get(eid)
                    if session.closed or session.clarification or not session.authorised or not session.running:
                        outcomes.append({'entity_id': eid, 'status': 'skipped', 'reason': 'conversation no longer authorised'})
                        break
                    if record['expires'] < dt_util.utcnow() or not self._undo_current(record, state):
                        outcomes.append({'entity_id': eid, 'status': 'skipped', 'reason': 'expired or changed since the action'})
                        continue
                    async with asyncio.timeout(10):
                        await self.hass.services.async_call('light', op, data, blocking=True, context=context or Context())
                    outcomes.append({'entity_id': eid, 'status': 'attempted', 'reason': 'restore requested'})
                except (HomeAssistantError, TimeoutError, ValueError, TypeError) as err:
                    outcomes.append({'entity_id': eid, 'status': 'failed', 'reason': str(err)})
            self.timeline.add('voice', 'Undo recent light changes', str(outcomes))
            result = {'undo': outcomes, 'summary': 'Restore recent light changes',
                      'recorded_at': dt_util.utcnow().isoformat()}
            session.last_action = result
            return result
