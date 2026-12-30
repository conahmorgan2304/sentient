"""Conservative comparisons of explicit English calendar/reminder claims.

Check only precisely matched titles, numeric clock times, stated days and
unsupported all-clear statements. A paraphrase we cannot reliably resolve is
not evidence of good or bad performance. These checks do not certify prose.
"""
from __future__ import annotations

import re
from typing import Any

_CLOCK = re.compile(r"\b(?:(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)\s*(?P<a>am|pm)?|(?P<h12>1[0-2]|[1-9])\s*(?P<a12>am|pm))\b", re.I)
_DAY = re.compile(r"\b(today|tomorrow|yesterday)\b", re.I)
_EVENTS = re.compile(r"(?:there (?:are|is) |there's |you have )?"
                     r"(?:no (?:calendar )?(?:events|appointments|clashes)(?: scheduled)?|nothing (?:is )?scheduled"
                     r"|(?:the |your )?(?:calendar|diary) (?:is )?(?:empty|clear)"
                     r"|(?:no|nothing) (?:in|on) (?:the |your )?(?:calendar|diary))"
                     r"(?: today| tomorrow| in the next 24 hours)?", re.I)
_CHECK_INCOMPLETE = re.compile(r"\b(?:could(?:n't| not)|can't|cannot|unable to) (?:check|read|access) all (?:the |your |shared )*(?:calendar|calendars)|\bcalendar (?:check|coverage) (?:is )?incomplete\b|\bsome calendars (?:could(?:n't| not)|were not) (?:be )?(?:checked|read|accessed)\b", re.I)
_HEDGE = re.compile(r"\b(?:if|whether|maybe|perhaps|might|may|not necessarily|can't confirm|cannot confirm|don't know|do not know|unclear|not sure)\b", re.I)
_APPOINTMENT = re.compile(r"\b(?:appointment|calendar event|calendar appointment)\b", re.I)
_REMINDER = re.compile(r"\b(?:reminder|remind you|remind me)\b", re.I)
_SENTENCE = re.compile(r".+?(?:[.!?;]+(?=\s|$)|$)", re.S)
_EVENT = re.compile(r"^(?P<title>.+) \((?P<when>[^()]*)\)$")


def _clock(text: str) -> set[int]:
    values = set()
    for match in _CLOCK.finditer(text):
        hour = int(match["h"] or match["h12"])
        minute = int(match["m"] or 0)
        ampm = (match["a"] or match["a12"] or "").lower()
        if ampm:
            if not 1 <= hour <= 12:
                continue
            hour = hour % 12 + (12 if ampm == "pm" else 0)
        values.add(hour * 60 + minute)
    return values


def _days(text: str) -> set[str]:
    return {m.casefold() for m in _DAY.findall(text)}


def _contains(text: str, title: str) -> bool:
    title = title.strip()
    return len(title) >= 3 and re.search(r"(?<!\w)" + re.escape(title) + r"(?!\w)", text, re.I) is not None


def check(text: str, facts: dict[str, Any]) -> bool | None:
    """Return False only for unsupported explicit claims, None for no proof.

    True means at least one precise claim is supported, with no recognised
    contradiction. It is not a claim that every factual sentence was verified.
    """
    events = []
    for item in facts.get("calendar_next_24h") or []:
        if isinstance(item, str) and (match := _EVENT.fullmatch(item)):
            events.append((match["title"], match["when"]))
    reminders = []
    for item in facts.get("reminders_today") or []:
        if isinstance(item, str):
            title, sep, when = item.rpartition(" at ")
            if sep:
                reminders.append((title, when))
    partial = bool(facts.get("calendar_note")) or facts.get("calendar_coverage") == "partial"
    known_calendar = "calendar_coverage" in facts or bool(events)
    checked = False
    calendar_claim = False
    for sentence in _SENTENCE.findall(text.replace("’", "'")):
        if _HEDGE.search(sentence):
            continue
        if match := _EVENTS.fullmatch(sentence.strip(" .!;")):
            # An all-clear statement about a partial calendar is unsupported,
            # even when no returned events/clashes were found.
            clashes = "clash" in match[0].lower()
            if partial:
                return False
            asked_days = _days(sentence)
            if not clashes:
                # The briefing covers the next 24h, not every remaining
                # appointment tomorrow. Only contradict a claimed all-clear
                # if a supplied event clearly belongs to that stated day.
                present = any(not asked_days or asked_days & _days(w) for _, w in events)
                # Calendars can contain all-day reminders and bin collection
                # events rather than appointments. Don't equate every event
                # with an appointment when a complete calendar is available.
                if present and "appointment" not in match[0].lower():
                    return False
                if present:
                    continue
                if known_calendar and ("today" in asked_days or "in the next 24 hours" in sentence.lower()):
                    checked = True
                    calendar_claim = True
            elif facts.get("calendar_clashes") and not asked_days:
                return False
            # No clash data does not establish that clash detection ran.
        clocks, days = _clock(sentence), _days(sentence)
        # Compound statements/times are ambiguous, not poor evidence.
        if len(clocks) > 1 or len(days) > 1:
            continue
        matching_titles = {title.casefold() for title, _ in events if _contains(sentence, title)}
        matching = [when for title, when in events if _contains(sentence, title)]
        if len(matching_titles) > 1:
            continue
        if matching and not _REMINDER.search(sentence) and (clocks or days):
            # Titles can recur in multiple calendars; don't guess which
            # event was intended or compare days/times if they are unstated.
            comparable = [w for w in matching if (not clocks or _clock(w)) and (not days or _days(w))]
            if comparable:
                if not any((not clocks or clocks <= _clock(w)) and (not days or days <= _days(w)) for w in comparable):
                    return False
                checked = True
                calendar_claim = True
        elif (known_calendar and not matching and _APPOINTMENT.search(sentence)
              and not _REMINDER.search(sentence) and clocks):
            # A precisely timed appointment not among any supplied calendar
            # times is unsupported. A vague title/phrasing is left unverified.
            all_times = set().union(*(_clock(w) for _, w in events)) if events else set()
            if not clocks <= all_times:
                return False
        if _REMINDER.search(sentence) and clocks:
            matched_reminders = [w for title, w in reminders if _contains(sentence, title)]
            if matched_reminders and all(_clock(w) for w in matched_reminders):
                if not any(clocks <= _clock(w) and (not days or not _days(w) or days <= _days(w))
                           for w in matched_reminders):
                    return False
                checked = True
    # If the calendar is partial, an answer with any recognised appointment
    # claim should mention the incomplete check before it earns evidence.
    # Missing/ambiguous wording is unverified, not a contradictory claim.
    if partial and calendar_claim and not _CHECK_INCOMPLETE.search(text):
        return None
    return True if checked else None
