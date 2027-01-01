"""Answers to a few everyday questions without any AI, for when the AI voice agent has failed.

Home Assistant's own backup agent already handles lights, heating, timers and the time, but it can't answer
"is the house locked up?", "when's my next alarm?" or "did anyone come round?". Those come from Sentient's own
records, so they can be answered here, in plain words, before the request is handed to the backup agent.

Only questions are answered (never anything that could be a command), only from data the person may see (the
security check is filtered by their Home Assistant permissions), and in guest mode or a private room only the security question.
Switched off with "Answer common questions without the AI" (Settings → Voice backup).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import re
from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util

CONF_OFFLINE_ANSWERS = "offline_answers"

_QUESTION = re.compile(r"^\s*(is|are|was|were|did|do|does|have|has|any|anything|anyone|anybody|what|what's|whats|when|"
                       r"when's|who|which|how|can you tell)\b|\?\s*$", re.I)
_SCHEDULE_ITEMS = r"(?:(?:personal )?reminders?(?: and (?:scheduled )?alarms?)?|(?:scheduled )?alarms?(?: and (?:personal )?reminders?)?)"
COMING = re.compile(
    rf"^(?:can you tell me |tell me )?(?:"
    rf"(?:what|which) (?:{_SCHEDULE_ITEMS})(?: (?:have i (?:got|set)|do i have|are (?:set|coming up)))?"
    rf"|(?:what|which|when)(?: is| are|'s) (?:my |the |our )?(?:next |scheduled |personal )?{_SCHEDULE_ITEMS}"
    rf"|(?:do i have|have i got|are there|any)(?: any)? {_SCHEDULE_ITEMS}"
    r"|what(?:'s| is) coming up|what do i have coming up)[?.!]*$", re.I)
# the question is about the log itself ("according to the visitor log…", "has anyone been logged?"): an empty log is
# then the answer, not a reason to look at the cameras (self-test 15 Dec, after 1.61.0 sent it all to the AI)
VISITOR_LOG = re.compile(r"\b(visitor log|the log|logged|recorded)\b", re.I)
# The existing today receipt is narrower than the answer matcher. Yesterday
# has its own positive-record receipt below; neither proves every detection.
_VISIT_RECEIPT = re.compile(
    r"^(?:(?:did|has|have) (?:anyone|anybody|someone) (?:come round|been round|called round|"
    r"come to the door|been to the door|knocked(?: at the door)?|rang(?: the (?:bell|doorbell))?|"
    r"rung(?: the (?:bell|doorbell))?)|(?:were there any|any) visitors)(?: today)?[?.!]*$", re.I)
_LOG_RECEIPT = re.compile(
    r"^(?:(?:has|have) (?:anyone|anybody|someone) been (?:logged|recorded) at the door|"
    r"(?:what(?:'s| is) in|what does) the visitor log(?: say)?)(?: today)?[?.!]*$", re.I)
# Explicit present-day polar log question; not an assertion that the log covers every actual visit.
_VISITOR_POLAR_LOG = re.compile(
    r"(?:according to the visitor log(?: only)?(?: \(not camera motion or person detections\))?,? )?"
    r"has (?:any visitor|anyone|anybody) been (?:recorded|logged) at the (?:front )?door"
    r"(?: since local midnight)? today[?.!]*$", re.I)
# Exact day questions only. Today has the existing log-specific answer
# path; yesterday can confirm retained positive records, never absence or
# completeness. Other times must use the normal historical evidence lookup.
_TODAY_SUFFIX = r"(?: (?:today|so far today|since (?:local )?midnight))?[?.!]*"
_YESTERDAY_SUFFIX = r" yesterday[?.!]*"
_PARCEL_CORE = r"(?:has|have|did) (?:a|any|the) (?:parcel|parcels|delivery|deliveries) (?:come|came|arrive|arrived|been delivered)"
_PARCEL_TODAY = re.compile(_PARCEL_CORE + _TODAY_SUFFIX, re.I)
_PARCEL_YESTERDAY = re.compile(_PARCEL_CORE + _YESTERDAY_SUFFIX, re.I)
_VISITOR_CORE = (
    r"(?:(?:did|has|have) (?:anyone|anybody|someone) (?:come|came|been|called) (?:round|to the (?:front )?door)"
    r"|(?:did|has|have) (?:anyone|anybody|someone) (?:knock(?:ed)?(?: at the (?:front )?door)?"
    r"|ring|rang|rung)(?: the (?:bell|doorbell))?"
    r"|who (?:came|called|has come|has called|has been) (?:round|to the (?:front )?door)"
    r"|who (?:rang|has rung) the (?:bell|doorbell)"
    r"|(?:were there any|have we had any|any) visitors)"
)
_VISITOR_TODAY = _VISITOR_CORE + _TODAY_SUFFIX
_VISITOR_YESTERDAY = re.compile(_VISITOR_CORE + _YESTERDAY_SUFFIX, re.I)
VISITORS = re.compile(
    rf"^(?:{_VISIT_RECEIPT.pattern}|{_LOG_RECEIPT.pattern}|{_VISITOR_POLAR_LOG.pattern}|{_VISITOR_TODAY}|"
    rf"{_PARCEL_TODAY.pattern}|{_VISITOR_YESTERDAY.pattern}|{_PARCEL_YESTERDAY.pattern})$", re.I)
SECURITY = re.compile(
    r"^(?:(?:is|are) (?:the |our |my )?(?:house|home|everything|all|we) (?:all |still |currently )?"
    r"(?:locked up|locked|secure|safe)|(?:have|has) (?:i|we) (?:left|leave) (?:a|any|the)? ?"
    r"(?:doors?|windows?|gate) open)(?: (?:now|right now|at the moment))?[?.!]*$", re.I)
LEAD = "My AI isn't answering right now, so this is straight from the house: "


def current_house_security(text: str) -> bool:
    """Only a complete present-tense house check, never a history or named-device question."""
    from .instant import ANYTHING_OPEN

    return bool(SECURITY.fullmatch(text) or ANYTHING_OPEN.fullmatch(text))


def is_question(text: str) -> bool:
    from .sessions import COMMAND

    text = (text or "").strip()
    return bool(_QUESTION.search(text) or COMING.fullmatch(text)) and not COMMAND.search(text)


def _coming_up(rt: Any, question: str = "") -> str | None:
    from .watches import local_when

    wants_reminders = bool(re.search(r"\breminders?\b", question, re.I))
    wants_alarms = bool(re.search(r"\balarms?\b", question, re.I))
    parts = []
    if wants_alarms or not wants_reminders:
        alarms = getattr(rt, "alarms", None)
        upcoming = [a for a in (alarms.listing() if alarms else ()) if a["on"] and a["next"]]
        if upcoming:
            plural = bool(re.search(r"\balarms\b", question, re.I))
            listed = []
            for alarm in upcoming if plural else upcoming[:1]:
                when = dt_util.parse_datetime(alarm["next"])
                listed.append(alarm["name"] + (f" at {local_when(when)}" if when else ""))
            parts.append(("your alarms are " if len(listed) > 1 else "your next alarm is ") + "; ".join(listed))
        elif wants_alarms:
            parts.append("you have no alarms coming up")
    if wants_reminders or not wants_alarms:
        watches = getattr(getattr(rt, "watches", None), "watches", ())
        watches = watches() if callable(watches) else watches
        reminders = sorted((w for w in watches if w.kind == "reminder"), key=lambda w: w.until_dt)
        if reminders:
            listed = [f"“{w.what}” " + ("(repeating now)" if getattr(w, "reminder_active", False)
                      else f"at {local_when(w.until_dt)}") for w in reminders]
            parts.append("your " + ("reminder is " if len(listed) == 1 else "reminders are ") + "; ".join(listed))
        elif wants_reminders:
            parts.append("you have no reminders set")
    text = " and ".join(parts) if parts else "there are no alarms or reminders coming up"
    return text[0].upper() + text[1:] + "."


def _visitor_receipt(visitors, today, lines, question: str) -> bool:
    """Prove this answer used the actual requested day's records, not just a matching question."""
    try:
        text = " ".join(question.split())
        log_question = bool(_LOG_RECEIPT.fullmatch(text))
        if not (log_question or _VISIT_RECEIPT.fullmatch(text)):
            return False
        log = getattr(visitors, "log", None)
        if log is None:
            return False
        if not today:
            # A zero in the log is evidence about the log only, never proof of no real visitors.
            return log_question and bool(getattr(visitors, "_unsubs", ()))  # the retained log has loaded
        if len(today) > 3 or len(lines) != len(today):
            return False  # the offline answer summarises at most three recent records
        records = [row for row in log if not row.get("household")][:len(today)]
        if records != today:
            return False  # do not credit an older or unrelated summary
        start, now = dt_util.start_of_local_day(), dt_util.utcnow()
        return all((when := dt_util.parse_datetime(row.get("time") or "")) is not None
                   and when.tzinfo is not None and start <= when <= now
                   and isinstance(row.get("description"), str) and bool(row["description"].strip())
                   for row in records)
    except (AttributeError, TypeError, ValueError):
        return False  # receipt failure doesn't change what the existing fallback can say


def _visitors(rt: Any, *, empty_ok: bool = True, question: str = "",
              evidence: dict[str, bool] | None = None) -> str | None:
    visitors = getattr(rt, "visitors", None)
    if visitors is None:
        return None
    from .visitors import describe_visit

    question = " ".join(question.split())
    parcel_yesterday = bool(_PARCEL_YESTERDAY.fullmatch(question))
    if parcel_yesterday or _VISITOR_YESTERDAY.fullmatch(question):
        # A bounded local answer can confirm a recorded visitor or parcel, not
        # that every visitor was seen or that an empty 30-entry log proves none.
        day = dt_util.now().date() - timedelta(days=1)
        read_day = getattr(visitors, "records_for_day", None)
        if not callable(read_day):
            return None
        rows = [row for row in read_day(day)
                if (row.get("parcel_left") is True if parcel_yesterday else
                    row.get("kind") in ("delivery", "visitor", "neighbour", "child"))
                and isinstance(row.get("description"), str) and row["description"].strip()]
        if not rows:
            return None
        lines = [describe_visit(row) for row in rows[:3]]
        if evidence is not None and len(rows) <= 3 and all(row in getattr(visitors, "log", ()) for row in rows):
            evidence["from_records"] = True
        more = " More matching records are in the log." if len(rows) > 3 else ""
        return "The visitor log records: " + "; ".join(lines) + "." + more
    today = visitors.today()
    if _PARCEL_TODAY.fullmatch(question):
        # A delivery driver, or someone carrying a box, does not prove one
        # was left. A logged parcel is historical, not proof it is still there.
        parcels = [row for row in today if row.get("parcel_left") is True]
        if not parcels:
            return None
        lines = [describe_visit(row) for row in parcels[:3]]
        return "The visitor log records: " + "; ".join(lines) + "."
    if _VISITOR_POLAR_LOG.fullmatch(question):
        count = sum(not v.get("household") and v.get("kind") not in ("nobody", "household") for v in today)
        if evidence is not None:
            lines = [describe_visit(row) for row in today[:3]]
            if _visitor_receipt(visitors, today, lines, question):
                evidence["from_records"] = True
        if count:
            return f"Yes, the visitor log records {count} {'visit' if count == 1 else 'visits'} today."
        return "No, no visitors have been recorded in the visitor log today."
    if not today:
        # an empty log only means nobody rang or was logged: with the AI there, let it check the cameras rather than
        # say "nobody" (live 14 Dec, front door)
        if empty_ok and evidence is not None and _visitor_receipt(visitors, today, [], question):
            evidence["from_records"] = True
        return "nobody has been logged at the door today." if empty_ok else None
    lines = [describe_visit(row) for row in today[:3]]
    if evidence is not None and _visitor_receipt(visitors, today, lines, question):
        evidence["from_records"] = True
    more = f" ({len(today)} visits today in all)" if len(today) > 3 else ""
    return "; ".join(lines) + more + "."


async def async_answer(hass: HomeAssistant, rt: Any, text: str, context: Context | None, *,
                       evidence: dict[str, bool] | None = None, private: bool = False,
                       current: Callable[[], bool] | None = None) -> str | None:
    """A plain answer, or None; optionally return a proven local historical lookup receipt."""
    if evidence is not None:
        evidence.pop("from_records", None)
    if rt is None or not rt.options.get(CONF_OFFLINE_ANSWERS, True) or not is_question(text):
        return None
    guest = private or bool(getattr(getattr(rt, "speech", None), "guest_mode", False))
    try:
        if current is not None and not current():
            return None
        if current_house_security(" ".join(text.split())):
            from .security import check_for_voice

            report = await check_for_voice(hass, context)
            if current is not None and not current():
                return None
            verdict = (report.get("assessment") or {}).get("verdict")
            body = report["summary"] if verdict == "problem" else report.get("offline_explanation") or report["summary"]
            if (brain := getattr(rt, "brain", None)) is not None:
                brain.count("local")
            return LEAD + body
        if guest:
            return None  # guest/private rooms: alarms, reminders and visitors are household details
        if COMING.search(text):
            body = _coming_up(rt, text)
        elif VISITORS.fullmatch(" ".join(text.split())):
            body = _visitors(rt, question=text, evidence=evidence)
        else:
            # the same household matchers as instant answers, so the two never drift apart
            from .instant import household_answer
            from .llm_api import _entity_read_permission

            body = await household_answer(hass, rt, " ".join(text.split()), context,
                                          await _entity_read_permission(hass, context), evidence=evidence)
            if not body:
                return None
    except Exception:  # noqa: BLE001 - a local answer is a bonus; never stop the backup agent from trying
        return None
    if current is not None and not current():
        if evidence is not None:
            evidence.pop("from_records", None)
        return None
    if not body:
        return None
    if (brain := getattr(rt, "brain", None)) is not None:
        brain.count("local")  # answered from the house, no AI
    return LEAD + body
