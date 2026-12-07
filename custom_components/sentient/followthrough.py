"""Follow-through: did what someone just asked for actually happen?

When a device is told to do something within a minute of someone speaking to a
voice assistant, Sentient looks again a little later. If the device is offline
or didn't change, it says so on the speaker they used ("the heating didn't
respond, so it isn't on — it may be offline or its batteries may be flat").
Silent when it worked. No AI.
"""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import EVENT_CALL_SERVICE, EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .reasons import because
from .numeric import finite_float

if TYPE_CHECKING:
    from .speech import SpeechRouter
    from .timeline import Timeline

_LOGGER = logging.getLogger(__name__)

VOICE_RECENT = timedelta(seconds=90)
# a voice turn's context: the satellite's own state changes and the service calls its pipeline makes share it
VOICE_TURN_KEEP = timedelta(minutes=2)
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


class FollowThrough:
    """Checks that voice requests to devices actually happened."""

    def __init__(self, hass: HomeAssistant, speech: SpeechRouter, timeline: Timeline) -> None:
        self.hass = hass
        self.speech = speech
        self.timeline = timeline
        self._voice: tuple[str, datetime] | None = None  # the satellite last spoken to
        self.own_contexts: set[str] = set()  # changes the house made itself (not checked here)
        self._unsubs: list = []
        # entity -> what the latest voice request wants from it, whether it has got there yet, and its check
        self._pending: dict[str, dict[str, Any]] = {}
        # context IDs of real voice turns (a satellite's pipeline run or a conversation turn) and when they were seen
        self._turns: dict[str, datetime] = {}
        # heaters about to be switched on for a voice temperature request: the task and the contexts it made
        self._switching: dict[str, dict[str, Any]] = {}
        # what became of recent requests, linked by the request's context (the job) and step — never its words
        self.records: deque[dict[str, Any]] = deque(maxlen=RECORDS_KEEP)
        self._records_stamp: Any = None
        self._steps: dict[tuple[str, str], int] = {}
        self._stopped = False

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
        for switching in self._switching.values():
            self._cancel(switching)
        self._switching.clear()
        self._turns.clear()
        self._voice = None
        self.records.clear()
        self._steps.clear()

    @callback
    def note_turn(self, context) -> None:
        """Remember a conversation turn's context, so a device change it makes can be told from a hand-made one."""
        if self._stopped or context is None or not getattr(context, "id", None):
            return
        now = dt_util.utcnow()
        self._turns = {cid: seen for cid, seen in self._turns.items() if now - seen <= VOICE_TURN_KEEP}
        self._turns[context.id] = now
        while len(self._turns) > 50:
            self._turns.pop(next(iter(self._turns)))

    def voice_turn(self, context) -> bool:
        """True when a service call's context belongs to a real voice or conversation turn seen in the last minutes."""
        if context is None:
            return False
        now = dt_util.utcnow()
        return any(cid is not None and (seen := self._turns.get(cid)) is not None and now - seen <= VOICE_TURN_KEEP
                   for cid in (context.id, context.parent_id))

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
                "reached_at", "moved_again", "superseded_by")
        return [{k: r[k] for k in keep if r.get(k) is not None}
                for r in reversed(self.records) if r.get("entity_id") == entity_id][:5]

    def _current(self, entity_id, pending):
        return not self._stopped and self._pending.get(entity_id) is pending and pending.get('stamp') == self._stamp()

    @callback
    def _state(self, event: Event) -> None:
        if self._stopped:
            return
        new = event.data.get("new_state")
        if new is not None and new.domain == "assist_satellite" and new.state in VOICE_STATES:
            self._voice = (new.entity_id, dt_util.utcnow())
            # the satellite writes its state with the pipeline run's context, and the run's commands carry it too
            self.note_turn(new.context)
        if new is not None and (pending := self._pending.get(new.entity_id)):
            if worked(new, pending["want"]):
                # it got there — even if someone changes it again afterwards (switching the light back by hand),
                # the request worked
                if not pending["reached"] and (record := pending.get("record")) is not None:
                    record["reached_at"] = dt_util.utcnow().isoformat()
                pending["reached"] = True
            elif pending["reached"] and (record := pending.get("record")) is not None:
                record["moved_again"] = {"to": new.state, "cause": cause_of(self.hass, new.context)}

    def recent_voice(self) -> str | None:
        if self._voice and dt_util.utcnow() - self._voice[1] <= VOICE_RECENT:
            return self._voice[0]
        return None

    @callback
    def _call(self, event: Event) -> None:
        domain, service = event.data.get("domain"), event.data.get("service")
        from .own import is_own

        if self._stopped:
            return
        if domain == "climate" and self._switching:
            self._newer_climate_call(event)
        if (domain not in DOMAINS or event.context.parent_id or event.context.id in self.own_contexts
                or is_own(self.hass, event.context)):
            return  # automations and scripts have a parent; the house's own changes are its business
        satellite = self.recent_voice()
        if satellite is None:
            return
        data = dict(event.data.get("service_data") or {})
        want = expected(domain, service, data)
        if want is None:
            return
        try:
            from homeassistant.helpers.service import async_extract_referenced_entity_ids

            call = ServiceCall(self.hass, domain, service, data)
            selected = async_extract_referenced_entity_ids(self.hass, call)
            targets = sorted(e for e in {*selected.referenced, *selected.indirectly_referenced} if e.startswith(f"{domain}."))
        except Exception:  # noqa: BLE001
            targets = [e for e in ([data.get("entity_id")] if isinstance(data.get("entity_id"), str) else data.get("entity_id") or [])]
        if not targets or len(targets) > 6:
            return  # whole-house commands are too broad to judge sensibly

        if domain == "climate" and service == "set_temperature" and "hvac_mode" not in data and self.voice_turn(event.context):
            # "turn the heater up to 20" on a heater that's off: Home Assistant's temperature command leaves it
            # off, so switch it on first and send the temperature again (some heaters reset it when they start).
            # Only for the voice turn's own command: a setpoint changed by hand while a satellite happens to be in
            # use elsewhere is not a request to start heating.
            for entity_id in targets:
                if (st := self.hass.states.get(entity_id)) is not None and st.state == "off":
                    if old := self._switching.pop(entity_id, None):
                        self._cancel(old)
                    switching = {"child": None, "origin": event.context.id}
                    self._switching[entity_id] = switching
                    switching["task"] = self.hass.async_create_task(
                        self._async_switch_on(entity_id, data, event.context, switching))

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
            pending = {"want": want, "satellite": satellite, "reached": False, 'stamp': self._stamp(),
                       'name': state.name if state else entity_id, "record": record}
            self._pending[entity_id] = pending
            pending["cancel"] = async_call_later(self.hass, CHECK_AFTER, self._later(entity_id, pending, late=False))

    @callback
    def _newer_climate_call(self, event: Event) -> None:
        """Any later command to a heater waiting to be switched on (an "off", another setpoint) wins over the switch-on."""
        data = dict(event.data.get("service_data") or {})
        try:
            from homeassistant.helpers.service import async_extract_referenced_entity_ids

            selected = async_extract_referenced_entity_ids(
                self.hass, ServiceCall(self.hass, "climate", str(event.data.get("service")), data))
            targets = {*selected.referenced, *selected.indirectly_referenced}
        except Exception:  # noqa: BLE001
            raw = data.get("entity_id")
            targets = {raw} if isinstance(raw, str) else set(raw or [])
        for entity_id in targets & set(self._switching):
            switching = self._switching[entity_id]
            if switching.get("child") is not None and event.context.id == switching["child"]:
                continue  # the switch-on's own commands
            self._switching.pop(entity_id, None)
            switching["cancelled"] = True
            if switching.get("phase") != "sending":
                self._cancel(switching)  # still waiting: stop before anything is sent
            else:
                # already on its way: a slow heater may still act on the switch-on after this newer command, so
                # once the switch-on's own call returns, this newer one is sent again and has the last word
                switching["newer"] = (str(event.data.get("service")), data, event.context)

    async def _async_switch_on(self, entity_id: str, data: dict[str, Any], context, switching=None) -> None:
        """Switch a heater that was asked for a temperature on, then give it the temperature again.

        Anything newer sent to the heater meanwhile (an "off", a different setpoint) wins: the switch-on stops.
        """
        from homeassistant.core import Context

        from .never import blocked

        if switching is None:
            switching = {"child": None, "origin": context.id}
            self._switching[entity_id] = switching
        try:
            await asyncio.sleep(1)  # let the temperature command itself land first
            switching["phase"] = "sending"
            st = self.hass.states.get(entity_id)
            if (self._stopped or switching.get("cancelled") or st is None or st.state != "off"
                    or blocked(self.hass, entity_id)):
                return
            modes = list(st.attributes.get("hvac_modes") or [])
            mode = next((m for m in ("heat", "heat_cool", "auto") if m in modes), None)
            if mode is not None:
                service, extra = "set_hvac_mode", {"hvac_mode": mode}
            elif int(st.attributes.get("supported_features") or 0) & 128:  # ClimateEntityFeature.TURN_ON
                service, extra = "turn_on", {}
            else:
                return
            temperature = {key: data[key] for key in ("temperature", "target_temp_low", "target_temp_high") if key in data}
            # a child of the voice request: the follow-through check already covers it, and the heating module
            # sees it as the person's own request, not the house's
            child = Context(parent_id=context.id, user_id=context.user_id)
            switching["child"] = child.id
            try:
                switching["sent"] = True
                await self.hass.services.async_call("climate", service, {"entity_id": entity_id, **extra},
                                                    blocking=True, context=child)
                if temperature and not switching.get("cancelled"):
                    await self.hass.services.async_call("climate", "set_temperature", {"entity_id": entity_id, **temperature},
                                                        blocking=True, context=child)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not switch %s on for a temperature change: %s", entity_id, err)
                await self._async_resend_newer(entity_id, switching)
                return
            if switching.get("cancelled"):
                # a newer command arrived while it was switching on; that command has the last word
                await self._async_resend_newer(entity_id, switching)
                return
            value = finite_float(temperature.get("temperature"))
            self.timeline.add("voice", f"Switched {st.name} on to heat" + (f" to {value:g}°" if value is not None else ""),
                              "it was off when it was asked for a temperature")
        except asyncio.CancelledError:
            return
        finally:
            if self._switching.get(entity_id) is switching:
                self._switching.pop(entity_id, None)

    async def _async_resend_newer(self, entity_id: str, switching: dict[str, Any]) -> None:
        """The switch-on was already sent when a newer command (an "off") came: send that command again, for this
        heater only, so it lands after the switch-on even on a slow heater."""
        newer = switching.pop("newer", None)
        if newer is None or not switching.get("sent") or self._stopped:
            return
        from homeassistant.core import Context

        service, data, context = newer
        data = {k: v for k, v in data.items() if k not in ("entity_id", "area_id", "device_id", "floor_id", "label_id")}
        try:
            await self.hass.services.async_call("climate", service, {**data, "entity_id": entity_id}, blocking=True,
                                                context=Context(parent_id=context.id, user_id=context.user_id))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not resend the newer command to %s after its switch-on: %s", entity_id, err)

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
        if pending["reached"] or status is True or (status is None and st is not None):
            self._pending.pop(entity_id, None)
            self._close(pending, "confirmed" if pending["reached"] or status is True else "can't tell", st)
            return
        offline = st is None or st.state in ("unavailable", "unknown")
        if not late and not offline:
            # not there yet but still talking to us: some devices report back slowly — look again later
            pending["cancel"] = async_call_later(self.hass, LATE_CHECK, self._later(entity_id, pending, late=True))
            return
        pending['reporting'] = True
        pending['task'] = self.hass.async_create_task(self._async_report([st], pending["want"], pending["satellite"], entity_id, pending))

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
            else " It may not have received the command."
        )
        message = f"I couldn't confirm the {what.lower()} was {verb} after the request.{why}"
        record = (pending or {}).get("record") or {}
        self.timeline.add("health", f"Unconfirmed voice request: {what} {verb}", "asked by voice; the requested state was not confirmed",
                          entity_id=entity_id, decision={
                              "kind": "request_evidence", "ai_used": False,
                              "evidence": {k: record.get(k) for k in ("service", "wanted", "job", "step", "observed",
                                                                         "report_age_s") if record.get(k) is not None},
                              "gaps": ["an unconfirmed request is not proof the device failed"]})
        try:
            with because(f"you asked for the {what.lower()} to be {verb} and it still wasn't after I checked"):
                await self.speech.async_say(message, "urgent", [satellite], source="followthrough")
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not report a failed action: %s", err)
        finally:
            if pending is not None and self._pending.get(entity_id) is pending:
                self._pending.pop(entity_id, None)
