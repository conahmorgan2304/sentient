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


def ready_calendar_facts(facts: dict[str, Any]) -> dict[str, Any]:
    """Prepare factual calendar/reminder clauses without doing date maths.

    The original gathered facts remain untouched for the evidence checker.
    Only recognise the exact formats gather_briefing supplies; unexpected rows
    remain verbatim. A local model can copy a ready clause rather than assemble
    one from nested data or turn a reminder into an appointment.
    """
    result = dict(facts)
    if isinstance(events := facts.get("calendar_next_24h"), list):
        result["calendar_next_24h"] = [
            f'{match["title"]} is {match["when"]}.' if isinstance(item, str) and (match := _EVENT.fullmatch(item))
            else item for item in events
        ]
    if isinstance(reminders := facts.get("reminders_today"), list):
        prepared = []
        for item in reminders:
            title, sep, when = item.rpartition(" at ") if isinstance(item, str) else ("", "", "")
            prepared.append(f"The reminder for {title} is at {when}." if sep and title and when else item)
        result["reminders_today"] = prepared
    return result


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


# describe_when supplies this exact local-day/start/end format. Keep each
# clock associated with its own day rather than comparing independent sets
# (which would allow tomorrow's end time to be used today).
_TIMED_EVENT = re.compile(
    r"^(?P<day>today|tomorrow|yesterday)(?: at)? (?P<start>\d{2}:\d{2})"
    r"(?: until (?:(?P<end_day>today|tomorrow|yesterday) )?(?P<end>\d{2}:\d{2}))?$", re.I)


def _event_clock_pairs(when: str) -> set[tuple[str, int]] | None:
    match = _TIMED_EVENT.fullmatch(when)
    if not match:
        return None
    start, end = _clock(match["start"]), _clock(match["end"] or "")
    if len(start) != 1 or (match["end"] and len(end) != 1):
        return None
    day = match["day"].casefold()
    pairs = {(day, clock) for clock in start}
    pairs.update(((match["end_day"] or day).casefold(), clock) for clock in end)
    return pairs



def deterministic_schedule_briefing(facts: dict[str, Any]) -> str | None:
    """Speak a wholly grounded, short English schedule without a model.

    Only use this when the entire selected content is a known calendar or
    reminder briefing. Unknown rows, other household sections and lengthy
    briefings still need the ordinary path. Never infer an all-clear.
    """
    if set(facts) - {"calendar_next_24h", "calendar_coverage",
                     "calendar_note", "reminders_today"}:
        return None
    coverage = facts.get("calendar_coverage")
    if coverage not in ("complete", "partial", None):
        return None
    events = facts.get("calendar_next_24h", [])
    reminders = facts.get("reminders_today", [])
    if not isinstance(events, list) or not isinstance(reminders, list):
        return None
    if events and coverage is None:
        return None
    if facts.get("calendar_note") and coverage != "partial":
        return None
    clauses = []
    for item in events:
        match = _EVENT.fullmatch(item) if isinstance(item, str) else None
        if not match:
            return None
        when = match["when"]
        if (_event_clock_pairs(when) is None
                and not re.fullmatch(r"(?:today|tomorrow|yesterday)(?: to (?:today|tomorrow|yesterday))?, all day", when, re.I)):
            return None
        clauses.append(f'{match["title"]} is {when}.')
    for item in reminders:
        title, sep, when = item.rpartition(" at ") if isinstance(item, str) else ("", "", "")
        if not sep or not title or len(_clock(when)) != 1 or _days(when) != {"today"}:
            return None
        clauses.append(f"The reminder for {title} is at {when}.")
    if coverage == "partial":
        clauses.append("The calendar check is incomplete.")
    elif coverage == "complete" and not clauses:
        # gather_briefing sets complete only after all configured calendars
        # returned usable results for this exact 24-hour window. The absence
        # of events in that window is itself a fact, not a whole-house or
        # all-day all-clear. An unconfigured or incomplete calendar cannot
        # reach this path. No model is needed to restate the scoped result.
        clauses.append("No events were found in the checked calendars for the next 24 hours.")
    # Retain all gathered schedule content or do not use the short path at all.
    if not 1 <= len(clauses) <= 4:
        return None
    return " ".join(clauses)


def basic_briefing_clauses(facts: dict[str, Any]):
    """Exact, bounded English facts suitable for a local draft or short briefing.

    Calendar coverage and reminder type are preserved. Other household
    content is never silently discarded; unknown fields use the usual path.
    """
    allowed = {"calendar_next_24h", "calendar_coverage", "calendar_note", "reminders_today",
               "weather", "local_time", "open_now", "unlocked_now"}
    if set(facts) - allowed:
        return None
    coverage = facts.get("calendar_coverage")
    if coverage not in (None, "complete", "partial") or (facts.get("calendar_note") and coverage != "partial"):
        return None
    events, reminders = facts.get("calendar_next_24h", []), facts.get("reminders_today", [])
    if not isinstance(events, list) or not isinstance(reminders, list) or events and coverage is None:
        return None
    clauses: list[str] = []
    mandatory = set()
    if "local_time" in facts:
        stamp = facts["local_time"]
        if (not isinstance(stamp, str) or not re.fullmatch(
                r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday) (?:0?[1-9]|[12]\d|3[01]) "
                r"(?:January|February|March|April|May|June|July|August|September|October|November|December), "
                r"(?:[1-9]|1[0-2]):[0-5]\d(?:am|pm)", stamp)):
            return None
        clauses.append(f"It's {stamp}.")
    if "weather" in facts:
        weather = facts["weather"]
        if not isinstance(weather, str) or not re.fullmatch(
                r"(?:clear night|cloudy|fog|hail|lightning|lightning rainy|partly cloudy|pouring|rainy|snowy|snowy rainy|sunny|windy|windy variant), "
                r"-?\d{1,3}(?:\.\d{1,3})?°[CF]", weather):
            return None
        clauses.append(f"It's {weather} out.")
    for value in events:
        match = _EVENT.fullmatch(value) if isinstance(value, str) else None
        if not match:
            return None
        when = match['when']
        if (_event_clock_pairs(when) is None
                and not re.fullmatch(r"(?:today|tomorrow|yesterday)(?: to (?:today|tomorrow|yesterday))?, all day", when, re.I)):
            return None
        mandatory.add(len(clauses))
        clauses.append(f"{match['title']} is {when}.")
    for value in reminders:
        title, sep, when = value.rpartition(" at ") if isinstance(value, str) else ("", "", "")
        if not sep or not title or len(_clock(when)) != 1 or _days(when) != {"today"}:
            return None
        if not re.fullmatch(r"(?:(?:[01]?\d|2[0-3]):[0-5]\d(?:am|pm)?|(?:1[0-2]|[1-9])(?:am|pm))(?: today)?", when, re.I):
            return None
        mandatory.add(len(clauses))
        clauses.append(f"The reminder for {title} is at {when}.")
    if coverage == "partial":
        mandatory.add(len(clauses))
        clauses.append("The calendar check is incomplete.")
    elif coverage == "complete" and not events:
        mandatory.add(len(clauses))
        clauses.append("No events were found in the checked calendars for the next 24 hours.")
    for field, state in (("open_now", "open"), ("unlocked_now", "unlocked")):
        if field not in facts:
            continue
        names = facts[field]
        if not isinstance(names, list) or not 1 <= len(names) <= 4 or any(
                not isinstance(name, str) or not name.strip() or len(name) > 100 or "\n" in name for name in names):
            return None
        mandatory.add(len(clauses))
        prefix = "The " + names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        clauses.append(f"{prefix} {'is' if len(names) == 1 else 'are'} {state}.")
    if not 1 <= len(clauses) <= 8 or len(mandatory) > 4:
        return None
    return clauses, mandatory


def deterministic_basic_briefing(facts):
    """Only a complete small basic briefing; preserve every selected fact."""
    # Keep the established schedule-only grammar/guard, including its strict
    # reminder-day requirement. The new path needs another actual basic fact.
    if (not set(facts) & {"weather", "local_time", "open_now", "unlocked_now"}
            or not set(facts) & {"calendar_coverage", "reminders_today"}):
        return None
    prepared = basic_briefing_clauses(facts)
    if prepared is None:
        return None
    clauses, _ = prepared
    if len(clauses) > 4:
        return None
    return " ".join(clauses)


def local_basic_briefing_shape(facts, context=""):
    """Choose ready clauses for an English diagnostic; no new facts or date maths."""
    from .local_shapes import LocalShape

    prepared = basic_briefing_clauses(facts)
    if prepared is None:
        return None
    clauses, mandatory = prepared
    fields = {f"include_{index + 1}": clause for index, clause in enumerate(clauses)}
    required = {f"include_{index + 1}" for index in mandatory}
    structure = {key: {"description": f"Include this exact {'required ' if key in required else ''}fact: {clause}",
                       "required": True, "selector": {"boolean": {}}} for key, clause in fields.items()}
    text = ("Choose up to four ready facts for a short household briefing. Include every required calendar, reminder, "
            "coverage warning or open/unlocked fact. Do not write new wording or dates. Include all if four or fewer unless "
            "the household context explicitly requires otherwise. Each field is true to include, false to omit.\n" + context
            + "\n" + "\n".join(f"{key}: {clause}" for key, clause in fields.items()))

    def decode(value):
        if (not isinstance(value, dict) or set(value) != set(fields)
                or any(type(v) is not bool for v in value.values()) or any(not value[key] for key in required)):
            return None
        selected = [clause for key, clause in fields.items() if value[key]]
        return " ".join(selected) if min(len(fields), 4) <= len(selected) <= 4 else None

    return LocalShape(text, structure, decode)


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
                def matches(when):
                    pairs = _event_clock_pairs(when)
                    if pairs is not None and clocks and days:
                        return (next(iter(days)), next(iter(clocks))) in pairs
                    return (not clocks or clocks <= _clock(when)) and (not days or days <= _days(when))

                if not any(matches(w) for w in comparable):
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
