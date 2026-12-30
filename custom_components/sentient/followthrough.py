"""Follow-through: did what someone just asked for actually happen?

When a device is told to do something by a voice assistant and that call
can be linked to the actual request, Sentient looks again a little later. If the device is offline
or didn't change, it says so on the speaker they used ("the heating didn't
respond, so it isn't on — it may be offline or its batteries may be flat").
Silent when it worked. No AI.

A temperature a thermostat hasn't taken by the first look is sent once more (battery thermostats on a slow radio or
a cloud service lose commands). Setting the same temperature twice does no harm, so only that is repeated, and only while
nobody and nothing else has touched the thermostat since.
"""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import EVENT_CALL_SERVICE, EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .reasons import because
from .numeric import finite_float

if TYPE_CHECKING:
    from .speech import SpeechRouter
    from .timeline import Timeline

_LOGGER = logging.getLogger(__name__)

VOICE_RECENT = timedelta(seconds=90)
CHECK_AFTER = 20  # seconds: the first look
LATE_CHECK = 90  # seconds: a device that hasn't caught up yet (a thermostat over a slow radio) gets this long more
# real devices only: helpers (input_boolean…) have no batteries to go flat
DOMAINS = {"light", "switch", "fan", "climate", "cover", "lock", "media_player",
           "vacuum", "water_heater", "humidifier", "valve"}
# someone speaking to it — not "responding", which is also the satellite reading out an announcement
VOICE_STATES = {"listening", "processing"}
_OFF = {"off", "closed", "locked", "idle", "standby", "docked", "paused"}
RECORDS_KEEP = 30  # recent request records (in memory only: a restart or "forget recent" clears them)


def cause_of(hass: HomeAssistant, context) -> str:
    """Who a state change came from, as far as its context shows: ours, a person, a parent context, or unknown."""
    from .own import is_own

    if context is None:
        return "unknown"
    if is_own(hass, context):
        return "ours"
    if context.user_id:
        return "a person"
    if context.parent_id:
        return "a parent context (an automation or script, not confirmed)"
    return "unknown"


def _seen(state) -> dict[str, Any]:
    if state is None:
        return {"observed": None, "report_age_s": None}
    age = (dt_util.utcnow() - state.last_reported).total_seconds() if getattr(state, "last_reported", None) else None
    return {"observed": state.state, "report_age_s": round(age) if age is not None else None}


def expected(domain: str, service: str, data: dict[str, Any]) -> tuple[str, Any] | None:
    """What a successful call should leave behind: ("on"|"off"|"state"|"temperature", value)."""
    if service in ("turn_on",):
        return ("on", None)
    if service in ("turn_off",):
        return ("off", None)
    if domain == "climate" and service == "set_hvac_mode":
        mode = data.get("hvac_mode")
        return ("off", None) if mode == "off" else ("state", mode)
    if domain in ("climate", "water_heater") and service == "set_temperature" and "temperature" in data:
        value = finite_float(data['temperature'])
        return ('temperature', value) if value is not None else None
    if domain == "cover" and service in ("open_cover", "close_cover"):
        return ("state", "open" if service == "open_cover" else "closed")
    if domain == "lock" and service in ("lock", "unlock"):
        return ("state", "locked" if service == "lock" else "unlocked")
    if domain == "valve" and service in ("open_valve", "close_valve"):
        return ("state", "open" if service == "open_valve" else "closed")
    return None


def worked(state, want: tuple[str, Any]) -> bool | None:
    """True if it did, False if it didn't, None if it can't tell."""
    if state is None:
        return None
    if state.state in ("unavailable", "unknown"):
        return False
    kind, value = want
    if kind == "on":
        return state.state not in _OFF
    if kind == "off":
        return state.state in _OFF or state.state == "off"
    if kind == "state":
        if value in ('open', 'closed') and state.domain in ('cover', 'valve'):
            if state.state in ('opening', 'closing'):
                return False
            position = finite_float(state.attributes.get('current_position'))
            if position is not None:
                return position >= 99 if value == 'open' else position <= 1
        return state.state == value
    if kind == "temperature":
        actual = finite_float(state.attributes.get('temperature'))
        return abs(actual - value) < 0.26 and state.state != 'off' if actual is not None else None
    return None


def set_but_off(state, want: tuple[str, Any]) -> bool:
    """A temperature request that landed on a thermostat that is switched off.

    A temperature alone leaves an off thermostat off (the voice is told so), so the setpoint is what to check: it
    took, the device simply isn't heating. Saying "it may not have received the command" there is wrong (live 15
    Dec: 21 was set at 08:14, then "I couldn't confirm the heating was set to 21" at 08:16).
    """
    if state is None or want[0] != "temperature" or state.state != "off":
        return False
    actual = finite_float(state.attributes.get("temperature"))
    return actual is not None and want[1] is not None and abs(actual - want[1]) < 0.26


class FollowThrough:
    """Checks that voice requests to devices actually happened."""

    def __init__(self, hass: HomeAssistant, speech: SpeechRouter, timeline: Timeline) -> None:
        self.hass = hass
        self.speech = speech
        self.timeline = timeline
        # Context ID -> (satellite, time, privacy/config stamp). Exact lineage only.
        # A collision between different satellites is a reason not to attribute.
        self._voices: dict[str, tuple[str | None, datetime, Any]] = {}
        self.own_contexts: set[str] = set()  # changes the house made itself (not checked here)
        self._unsubs: list = []
        # entity -> what the latest voice request wants from it, whether it has got there yet, and its check
        self._pending: dict[str, dict[str, Any]] = {}
        # what became of recent requests, linked by the request's context (the job) and step — never its words
        self.records: deque[dict[str, Any]] = deque(maxlen=RECORDS_KEEP)
        self._records_stamp: Any = None
        self._steps: dict[tuple[str, str], int] = {}
        self._stopped = False
        self._lags: dict[str, float] = {}  # thermostat -> seconds its last temperature took to show (memory only)

    @callback
    def async_start(self) -> None:
        self._stopped = False
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._state))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._call))

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        self.clear()
        while self._unsubs:
            self._unsubs.pop()()

    def _stamp(self):
        return (getattr(self.speech, '_privacy_generation', 0), getattr(self.speech, '_guest_generation', 0),
                getattr(self.speech, 'guest_mode', False), id(getattr(self.speech, 'options', None)))

    @staticmethod
    def _cancel(pending):
        if cancel := pending.get('cancel'):
            cancel()
        task = pending.get('task')
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()

    def clear(self):
        for pending in self._pending.values():
            self._cancel(pending)
        self._pending.clear()
        self._voices.clear()
        self.records.clear()
        self._steps.clear()
        self._lags.clear()

    def _close(self, pending: dict[str, Any], status: str, state=None, **extra: Any) -> None:
        """A request's record is finished: it goes into the recent records once, never twice."""
        record = pending.get("record")
        if record is None or record.get("status") != "sent":
            return
        record.update(status=status, closed=dt_util.utcnow().isoformat(), **_seen(state), **extra)
        if self._records_stamp != self._stamp():
            self.records.clear()  # guests or a privacy change since: nothing from before comes back
            self._records_stamp = self._stamp()
        self.records.append(record)

    def evidence_for(self, entity_id: str) -> list[dict[str, Any]]:
        """Recent request records for one device, newest first (none in guest mode or after a privacy change)."""
        if getattr(self.speech, "guest_mode", False) or self._records_stamp != self._stamp():
            return []
        keep = ("service", "wanted", "job", "step", "status", "sent", "closed", "observed", "report_age_s",
                "sent_again", "reached_at", "moved_again", "superseded_by")
        return [{k: r[k] for k in keep if r.get(k) is not None}
                for r in reversed(self.records) if r.get("entity_id") == entity_id][:5]

    def _current(self, entity_id, pending):
        return not self._stopped and self._pending.get(entity_id) is pending and pending.get('stamp') == self._stamp()

    @callback
    def _state(self, event: Event) -> None:
        if self._stopped:
            return
        new = event.data.get("new_state")
        old = event.data.get("old_state")
        if (new is not None and new.domain == "assist_satellite" and new.state in VOICE_STATES
                and (old is None or old.state != new.state)):
            # A metadata/volume update while listening is not a pipeline run.
            self.note_voice(new.context, new.entity_id)
        if new is not None and (pending := self._pending.get(new.entity_id)):
            if worked(new, pending["want"]):
                # it got there — even if someone changes it again afterwards (switching the light back by hand),
                # the request worked
                if not pending["reached"] and (record := pending.get("record")) is not None:
                    record["reached_at"] = dt_util.utcnow().isoformat()
                    if pending["want"][0] == "temperature" and not pending.get("sent_again"):
                        self._lags[new.entity_id] = (dt_util.utcnow() - pending["sent"]).total_seconds()
                if pending.get("told") and not pending["reached"] and self._current(new.entity_id, pending):
                    # the voice said it hadn't happened: say that it has now, once, and stop watching
                    self._pending.pop(new.entity_id, None)
                    self._cancel(pending)
                    pending["reached"] = True
                    self._close(pending, "confirmed late", new)
                    pending["task"] = self.hass.async_create_task(self._async_caught_up(new.entity_id, pending))
                    return
                pending["reached"] = True
            elif pending["reached"] and (record := pending.get("record")) is not None:
                record["moved_again"] = {"to": new.state, "cause": cause_of(self.hass, new.context)}

    @callback
    def told(self, entity_id: str, context_id: str | None = None, want=None) -> None:
        """The voice has just said this device hasn't done it yet (verify.py): later, say only what's new."""
        if ((pending := self._pending.get(entity_id)) is not None and context_id is not None
                and (pending.get("record") or {}).get("job") == context_id
                and (want is None or pending["want"] == want) and self._current(entity_id, pending)):
            pending["told"] = True

    @callback
    def watching(self, entity_id: str, context_id: str | None = None, want=None) -> bool:
        """This device's latest voice request is still being watched, and a failure will be said out loud."""
        pending = self._pending.get(entity_id)
        return (pending is not None and self._current(entity_id, pending)
                and (context_id is None or (pending.get("record") or {}).get("job") == context_id)
                and (want is None or pending["want"] == want)
                and not pending["reached"]
                and not pending.get("told") and not pending.get("reporting"))

    def slow(self) -> set[str]:
        """Thermostats whose last temperature took longer to show than a reply waits for."""
        from .verify import WINDOW

        return {entity_id for entity_id, lag in self._lags.items() if lag > WINDOW}

    async def _async_caught_up(self, entity_id: str, pending: dict[str, Any]) -> None:
        """A device the voice said hadn't done it yet has now: one short line on the speaker they used. English here;
        speech puts it into the house's language like follow-through's other lines."""
        from .verify import CAUGHT_UP, _name

        try:
            message = CAUGHT_UP.format(a=_name(pending["name"]))
            with because("the voice said it hadn't happened yet, and now it has"):
                await self.speech.async_say(message, "normal", [pending["satellite"]], source="followthrough")
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not say a device caught up: %s", err)

    @callback
    def note_voice(self, context, satellite: str | None) -> None:
        """Record the real pipeline context, never just which speaker was recently listening."""
        if (self._stopped or context is None or not satellite or not satellite.startswith("assist_satellite.")
                or self.hass.states.get(satellite) is None or getattr(self.speech, "guest_mode", False)):
            return
        now, stamp = dt_util.utcnow(), self._stamp()
        self._voices = {key: row for key, row in self._voices.items()
                        if now - row[1] <= VOICE_RECENT and row[2] == stamp}
        prior = self._voices.get(context.id)
        speaker = satellite if prior is None or prior[0] == satellite else None
        self._voices[context.id] = (speaker, now, stamp)
        while len(self._voices) > 100:
            self._voices.pop(next(iter(self._voices)))

    def recent_voice(self, context_id: str | None) -> str | None:
        """Evidence of this particular request, not temporal proximity."""
        row = self._voices.get(context_id)
        if row and dt_util.utcnow() - row[1] <= VOICE_RECENT and row[2] == self._stamp():
            return row[0]
        return None

    @staticmethod
    def _again(domain: str, service: str, data: dict[str, Any], state) -> dict[str, Any] | None:
        """What to send once more if a thermostat doesn't take its temperature, and how it stood when asked."""
        if domain != "climate" or service != "set_temperature" or state is None or state.state == "off":
            return None  # a temperature never starts a heater that's off, so there's nothing to repeat there
        return {"data": {k: data[k] for k in ("temperature", "hvac_mode") if k in data},
                "state": state.state, "setpoint": finite_float(state.attributes.get("temperature"))}

    @callback
    def _touched(self, event: Event) -> None:
        """Something else has since told a thermostat what to do (a put-back, a schedule, an automation): the voice's
        temperature is no longer the last word, so it must not be sent again."""
        if event.data.get("domain") not in ("climate", "homeassistant"):
            return
        waiting = [eid for eid, pending in self._pending.items() if pending.get("again") or pending.get("retry_ready")]
        if not waiting:
            return
        from .verify import targets

        data = dict(event.data.get("service_data") or {})
        named = data.get("entity_id")
        named = {named} if isinstance(named, str) else {e for e in named or () if isinstance(e, str)}
        named.update(targets(self.hass, "climate", str(event.data.get("service")), data))
        for entity_id in waiting:
            if entity_id in named or "all" in named:
                self._pending[entity_id]["again"] = None
                self._pending[entity_id]["retry_ready"] = None

    async def _async_send_again(self, entity_id: str, pending: dict[str, Any], again: dict[str, Any]) -> None:
        from .own import own_context

        # A manual command or privacy/lifecycle change may have occurred
        # after the check scheduled this task. Recheck immediately at dispatch.
        state = self.hass.states.get(entity_id)
        if (not self._current(entity_id, pending) or pending.get("retry_ready") is not again
                or state is None or state.state != again["state"]
                or finite_float(state.attributes.get("temperature")) != again["setpoint"]):
            return
        pending["retry_ready"] = None
        pending["record"]["sent_again"] = pending["sent_again"] = True
        _LOGGER.info("Sentient: %s hadn't taken the temperature asked for; sending it once more", entity_id)
        try:
            await self.hass.services.async_call(
                "climate", "set_temperature", {"entity_id": entity_id, **again["data"]}, blocking=True,
                context=own_context(self.hass, "asked for by voice; sent again because the thermostat hadn't changed"))
        except Exception as err:  # noqa: BLE001 - the later look reports it
            _LOGGER.debug("Could not send a temperature again: %s", err)

    @callback
    def _call(self, event: Event) -> None:
        domain, service = event.data.get("domain"), event.data.get("service")
        from .own import is_own

        if self._stopped:
            return
        self._touched(event)
        if (domain not in DOMAINS or event.context.parent_id or event.context.id in self.own_contexts
                or is_own(self.hass, event.context)):
            return  # automations and scripts have a parent; the house's own changes are its business
        satellite = self.recent_voice(event.context.id)
        if (satellite is None and event.context.id not in self._voices
                and (domain, service) == ("climate", "set_temperature") and not event.context.user_id):
            # HassClimateSetTemperature may omit the request context. The
            # existing verifier identifies that call by its actual active
            # provider task (speech_attempt), never by adjacent activity.
            from .voice_actions import speech_attempt

            attempt = speech_attempt.get()
            if attempt is not None:
                satellite = self.recent_voice(attempt.get("followthrough_context"))
        if satellite is None and not self._pending:
            return
        data = dict(event.data.get("service_data") or {})
        want = expected(domain, service, data)
        if want is None:
            return
        from .verify import targets as resolve_targets

        targets = resolve_targets(self.hass, domain, service, data)
        if satellite is None:
            # A dashboard or other independent call is not a voice request,
            # but it is a newer writer. Do not attribute its later report to
            # the outstanding voice command or speak a superseded failure.
            for entity_id in targets:
                old = self._pending.get(entity_id)
                if old is not None and not old["reached"]:
                    current = self._current(entity_id, old)
                    self._pending.pop(entity_id, None)
                    self._cancel(old)
                    if current:
                        self._close(old, "superseded", self.hass.states.get(entity_id),
                                    superseded_by="another device command")
            return
        if not targets or len(targets) > 6:
            return  # whole-house commands are too broad to judge sensibly

        job = event.context.id
        for entity_id in targets:
            step = self._steps.get((job, entity_id), 0) + 1
            self._steps[(job, entity_id)] = step
            while len(self._steps) > 200:
                self._steps.pop(next(iter(self._steps)))
            # the newest request for a device is the one that counts: "20 degrees… actually make it 21"
            if old := self._pending.pop(entity_id, None):
                self._cancel(old)
                same_job = (old.get("record") or {}).get("job") == job
                self._close(old, "superseded", self.hass.states.get(entity_id),
                            superseded_by=f"step {step}, not separately verified" if same_job else "a newer request")
            state = self.hass.states.get(entity_id)
            record = {"entity_id": entity_id, "service": f"{domain}.{service}", "wanted": "/".join(
                str(v) for v in want if v is not None), "job": job, "step": step, "status": "sent",
                "sent": dt_util.utcnow().isoformat()}
            pending = {"want": want, "sent": dt_util.utcnow(), "satellite": satellite, "reached": False, 'stamp': self._stamp(),
                       "again": self._again(domain, service, data, state),
                       'name': state.name if state else entity_id, "record": record}
            self._pending[entity_id] = pending
            pending["cancel"] = async_call_later(self.hass, CHECK_AFTER, self._later(entity_id, pending, late=False))

    def _later(self, entity_id: str, pending: dict[str, Any], late: bool):
        @callback
        def _run(_now: datetime) -> None:
            self._check(entity_id, pending, late)

        return _run

    @callback
    def _check(self, entity_id: str, pending: dict[str, Any], late: bool) -> None:
        if not self._current(entity_id, pending):
            if self._pending.get(entity_id) is pending:
                self._pending.pop(entity_id, None)
            return  # a newer request or lifecycle/privacy change took over
        if pending.get('reporting'):
            return
        st = self.hass.states.get(entity_id)
        status = worked(st, pending['want'])
        if set_but_off(st, pending["want"]):
            self._pending.pop(entity_id, None)
            self._close(pending, "set, switched off", st)
            pending['task'] = self.hass.async_create_task(self._async_say_set_but_off(st, pending))
            return
        if pending["reached"] or status is True or (status is None and st is not None):
            self._pending.pop(entity_id, None)
            self._close(pending, "confirmed" if pending["reached"] or status is True else "can't tell", st)
            return
        offline = st is None or st.state in ("unavailable", "unknown")
        if not late and not offline:
            # not there yet but still talking to us: some devices report back slowly — look again later
            pending["cancel"] = async_call_later(self.hass, LATE_CHECK, self._later(entity_id, pending, late=True))
            again, pending["again"] = pending.get("again"), None  # once only
            if (again and st.state == again["state"]
                    and finite_float(st.attributes.get("temperature")) == again["setpoint"]):
                pending["retry_ready"] = again
                pending["task"] = self.hass.async_create_task(self._async_send_again(entity_id, pending, again))
            return
        pending['reporting'] = True
        pending['task'] = self.hass.async_create_task(self._async_report([st], pending["want"], pending["satellite"], entity_id, pending))

    async def _async_say_set_but_off(self, st, pending: dict[str, Any]) -> None:
        """The setpoint took but the thermostat is off: say that plainly, once, on the speaker they used."""
        name = (st.name or pending["name"]).lower()
        value = pending["want"][1]
        message = (f"The {name} is set to {value:g} degrees, but it's switched off, so it won't heat until it's "
                   "turned on.")
        try:
            with because(f"you asked for the {name} to be set to {value:g} degrees while it was switched off"):
                await self.speech.async_say(message, "normal", [pending["satellite"]], source="followthrough")
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not say a thermostat is off: %s", err)

    async def _async_report(self, failed: list, want, satellite: str, entity_id=None, pending=None) -> None:
        if pending is not None:
            if not self._current(entity_id, pending):
                return
            current = self.hass.states.get(entity_id)
            if pending['reached'] or worked(current, want) is True:
                self._pending.pop(entity_id, None)
                self._close(pending, "confirmed", current)
                return
            self._close(pending, "unconfirmed", current)
            failed = [current] if current is not None else []
        failed = [s for s in failed if s is not None]
        if not failed and pending is None:
            return
        names = [s.name for s in failed] or [pending['name']]
        what = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        offline = all(s.state in ("unavailable", "unknown") for s in failed)
        kind, value = want
        verb = f"set to {value:g} degrees" if kind == "temperature" else str(value) if kind == "state" else kind
        why = (
            " It looks offline. If it runs on batteries, they may be flat." if offline
            else " I sent it twice, but it hasn't changed." if (pending or {}).get("sent_again")
            else " It may not have received the command."
        )
        message = f"I couldn't confirm the {what.lower()} was {verb} after the request.{why}"
        record = (pending or {}).get("record") or {}
        told = bool((pending or {}).get("told"))
        # One phone notification, not two: the spoken report below goes to the phones as an urgent announcement, so
        # this entry doesn't as well (spoken_too). When the voice has already said it hadn't happened, nothing is
        # said again (told), and this entry is the only notice.
        self.timeline.add("health", f"Unconfirmed voice request: {what} {verb}", "asked by voice; the requested state was not confirmed",
                          entity_id=entity_id, spoken_too=None if told else True, decision={
                              "kind": "request_evidence", "ai_used": False,
                              "evidence": {k: record.get(k) for k in ("service", "wanted", "job", "step", "observed",
                                                                         "report_age_s", "sent_again") if record.get(k) is not None},
                              "gaps": ["an unconfirmed request is not proof the device failed"]})
        if told:
            if pending is not None and self._pending.get(entity_id) is pending:
                self._pending.pop(entity_id, None)
            return
        try:
            with because(f"you asked for the {what.lower()} to be {verb} and it still wasn't after I checked"):
                await self.speech.async_say(message, "urgent", [satellite], source="followthrough")
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not report a failed action: %s", err)
        finally:
            if pending is not None and self._pending.get(entity_id) is pending:
                self._pending.pop(entity_id, None)
