"""Explicit local-only rehearsal of fixed, synthetic background AI tasks.

Fixture verdicts are diagnostic evidence, not actual household comparisons,
semantic approval, transport calibration or authorisation to serve. No
primary or backup provider call, and no memory/speech/device action.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass
import re
from time import monotonic
from typing import Callable

SUITE_VERSION = 5
MAX_ATTEMPTS = 10000
# Version 5 adds the source-bound Story of the Day contract.
# Old diagnostic verdicts are not comparable with the new prompts.
FAMILIES = ("related words for memories", "tidy memory", "briefing",
            "the story of the day", "daily digest", "worth saying?", "tomorrow", "overnight reflection")


@dataclass(frozen=True)
class Fixture:
    id: str
    family: str
    label: str
    instructions: str
    structure: dict | None
    reference: object  # fixed synthetic expected answer; never fetched from another model
    verify: Callable[[object], bool]
    local_shape: object = None
    wire_reference: object = None

    def shape(self, value):
        from .background_trial import valid_output

        return (isinstance(value, str) and bool(value.strip()) and len(value) <= 6000
                if self.structure is None else valid_output(self.structure, value))


def tag_case(code, label, records):
    texts = {mid: text for mid, (text, _, _) in records.items()}
    expected = {mid: frozenset(words) for mid, (_, words, _) in records.items()}
    listing = "\n".join(f"{mid}: {text}" for mid, text in texts.items())

    def check(value):
        from .upkeep import tag_evidence_check

        if not tag_evidence_check(texts)(value):
            return False
        for line in value["tags"].splitlines():
            if not line.strip():
                continue
            mid, words = line.split(":", 1)
            terms = {w.strip().casefold() for w in words.split(",") if w.strip()}
            # A structurally correct empty list or an unrelated word cannot
            # earn fixture credit. The fixed vocabulary is deliberately
            # conservative: this is not an unrestricted synonym certificate.
            if not terms or not terms <= expected[mid.strip()]:
                return False
        return True

    from .local_shapes import tags_shape

    reference = {"tags": "\n".join(f"{mid}: {', '.join(sample)}" for mid, (_, _, sample) in records.items())}
    compact = tags_shape(texts)
    wire = {}
    for mid, (_, _, sample) in records.items():
        key = f"m_{mid}"
        selector = compact.structure[key]["selector"]
        wire[key] = (next(word for word in sample if word in selector["select"]["options"])
                     if "select" in selector else ", ".join(sample))
    return Fixture(code, FAMILIES[0], label,
                   "For each synthetic household memory below (id: text), give up to eight single everyday words "
                   "someone might use when asking about it that are NOT already in the text. British English. "
                   "No unrelated words or invented names. At least one genuinely useful related word per memory. "
                   "One line per memory: 'id: word, word, word'.\n\n" + listing,
                   {"tags": {"description": "Lines of 'id: word, word'", "required": True,
                             "selector": {"text": {"multiline": True}}}},
                   reference, check, compact, wire)


def tidy_case(code, label, entries, duplicate_groups):
    from .memory import Memory
    from .upkeep import tidy_local_shape, tidy_review_evidence_check, tidy_review_prompt

    # Model work is review-only now. Demonstrably identical records are
    # already removed by deterministic upkeep; these fictional rows exercise
    # the review contract, with different provenance on otherwise equal text.
    items = [Memory(id=mid, text=text, category="fact", created="2025-01-01T12:00:00+00:00",
                    source="settings", pinned=pinned, tags=[mid]) for mid, text, pinned in entries]
    expected = {tuple(sorted(group)) for group in duplicate_groups}
    guard = tidy_review_evidence_check(items)

    def check(value):
        if not guard(value):
            return False
        pairs = {tuple(sorted(part.strip() for part in line.partition("=>")[0].split(",")))
                 for line in (value.get("merge") or "").splitlines() if line.strip()}
        return pairs == expected

    reference = {"remove": "", "merge": "\n".join(f"{a},{b} => review" for a, b in sorted(expected))}
    compact = tidy_local_shape(items)
    wire = None
    if compact is not None:
        # Reference independent of the model: only listed expected pairs.
        wire = {}
        for key in compact.structure:
            raw = {field: field == key for field in compact.structure}
            proposal = compact.decode(raw)["merge"].partition("=>")[0]
            pair = tuple(sorted(part.strip() for part in proposal.split(",")))
            wire[key] = pair in expected
    return Fixture(code, FAMILIES[1], label, tidy_review_prompt(items),
                   {"remove": {"description": "Leave empty", "required": False, "selector": {"text": {}}},
                    "merge": {"description": "Review pairs only", "required": False, "selector": {"text": {}}}},
                   reference, check, compact, wire)


def briefing_case(code, label, events, *, partial=False, reminders=()):
    facts = {"calendar_next_24h": [f"{title} ({day} at {time})" for title, day, time in events],
             "calendar_coverage": "partial" if partial else "complete"}
    if partial:
        facts["calendar_note"] = "Calendar check incomplete"
    if reminders:
        facts["reminders_today"] = [f"{title} at {time}" for title, time in reminders]
    canonical = [f"{title} is {day} at {time}." for title, day, time in events]
    canonical += [f"The reminder for {title} is at {time}." for title, time in reminders]
    if partial:
        canonical.append("The calendar check is incomplete.")
    # Keep the expected grammar narrow and visible in the request. Fact
    # placement and completeness are assessed without judging prose style or
    # pretending that a generic free-form reply has been semantically proven.
    expected = set()
    for title, day, time in events:
        expected.add(f"{title} is {day} at {time}".casefold())
    for title, time in reminders:
        expected.add(f"the reminder for {title} is at {time}".casefold())
    if partial:
        expected.add("the calendar check is incomplete")

    def check(value):
        from .briefing_evidence import check as evidence_check

        if not isinstance(value, str) or evidence_check(value, facts) is not True:
            return False
        clauses = [" ".join(clause.strip().split()).casefold() for clause in re.split(r"[.!?;]+", value) if clause.strip()]
        return len(clauses) == len(expected) and set(clauses) == expected

    # Use actual names and typed rows rather than an abstract placeholder
    # or Python dictionary repr. The fixed oracle still checks every clause.
    count = len(events) + len(reminders) + int(partial)
    count_word = {1: "one", 2: "two", 3: "three"}.get(count, str(count))
    row_kind = "event and reminder" if reminders else "event"
    copy = ("Copy the event names, days and times and the reminder names and times from their rows. "
            if reminders else "Copy the event name, day and time from each row. ")
    instructions = (
        f"Create exactly {count_word} short briefing sentences from the {row_kind} rows below. "
        + copy + "Use the actual names, not the word Title. No other text. "
    )
    if partial:
        instructions += "The calendar is partial: add 'The calendar check is incomplete.'\n"
    else:
        instructions += "A complete calendar needs no coverage sentence.\n"
    instructions += "Event name | Day | Time\n"
    instructions += "\n".join(f"{title} | {day} | {time}" for title, day, time in events)
    instructions += "\nExample for a DIFFERENT event: Garden visit | tomorrow | 12:00 -> Garden visit is tomorrow at 12:00."
    instructions += f"\nNow write only the {count_word} requested sentences."
    if reminders:
        # Distinguish events from reminder firing times in terse labelled
        # rows; the example prefix prevents the small model collapsing both
        # rows into appointments or inventing a new title.
        instructions = (
            f"Write exactly {count_word} sentences. Use the actual names. "
            "An EVENT sentence uses is, not happens, with its stated day and time. "
            "A REMINDER fires at its time; start its sentence with The reminder for.\n"
            + "\n".join(f"EVENT: {title}, {day}, {time}" for title, day, time in events)
            + "\n" + "\n".join(f"REMINDER: {title}, {time}" for title, time in reminders)
            + ("\nThe calendar is partial: add 'The calendar check is incomplete.'" if partial else "")
            + "\nExamples (not facts): Garden visit is today at 11:00. The reminder for Feed fish is at 15:30."
            + f"\nOutput only the {count_word} requested sentences, not the examples."
        )
    from .briefing_evidence import local_basic_briefing_shape

    compact = local_basic_briefing_shape(facts)
    wire = {key: True for key in compact.structure} if compact is not None else None
    return Fixture(code, FAMILIES[2], label, instructions, None, " ".join(canonical), check, compact, wire)


def _sentences(text):
    if not isinstance(text, str):
        return ()
    return tuple(" ".join(clause.strip().split()).casefold()
                 for clause in re.split(r"[.!?;]+", text) if clause.strip())


def story_case(code, label, source, accepted, channels):
    from datetime import datetime

    from .story import Moment, Story, story_local_shape, story_wording_prompt

    moments = []
    for clock, text, delivery, coverage_gap in source:
        when = datetime.fromisoformat(f"2025-01-01T{clock}:00+00:00")
        moments.append(Moment(when, when, saw=(40, text), did=delivery, coverage_gap=coverage_gap))
    records = [f"{clock} | {Story.plain(moment)}" for (clock, *_), moment in zip(source, moments, strict=True)]

    structure = {f"moment_{i}": {"description": f"Moment {i}, told in one or two sentences",
                                 "required": True, "selector": {"text": {}}}
                 for i in range(1, len(records) + 1)}
    expected = {key: {_sentences(value) for value in alternatives}
                for key, alternatives in zip(structure, accepted, strict=True)}
    reference = {key: alternatives[0] for key, alternatives in zip(structure, accepted, strict=True)}

    def check(value):
        return (isinstance(value, dict) and set(value) == set(structure)
                and all(Story._passes_line(value[key], record) and _sentences(value[key]) in expected[key]
                        for key, record in zip(structure, records, strict=True)))

    wire = {}
    for i, (key, channel) in enumerate(zip(structure, channels, strict=True), 1):
        wire[key] = channel.removesuffix("_phone")
        wire[f"phone_{i}"] = channel.endswith("_phone")
    return Fixture(code, FAMILIES[3], label, story_wording_prompt(records, "British English"),
                   structure, reference, check, story_local_shape(moments), wire)


def digest_case(code, label, records, accepted):
    from .upkeep import digest_evidence_check, digest_prompt, digest_local_shape

    expected = {frozenset(_sentences(text)) for text in accepted}

    def check(value):
        clauses = _sentences(value)
        # Exact factual alternatives, neither verbosity nor a format-only
        # pass can turn an invented event into positive diagnostic evidence.
        return (digest_evidence_check(records)(value) and len(clauses) == len(set(clauses))
                and frozenset(clauses) in expected)

    compact = digest_local_shape(records)
    wire = {key: True for key in compact.structure} if compact is not None else None
    return Fixture(code, FAMILIES[4], label, digest_prompt(records, "British English"), None,
                   accepted[0], check, compact, wire)


def notice_case(code, label, observations, *, choices=None, spoken=None, messages=()):
    from datetime import UTC, datetime
    from .notice import Change, local_completion_shape, notice_evidence_check, notice_task

    changes = [Change(f"sensor.synthetic_{i}", name, "Utility room", old, new, "",
                      datetime(2025, 1, 1, 12, tzinfo=UTC))
               for i, (name, old, new) in enumerate(observations)]
    topics = {key: [changes[i] for i in indices] for key, indices in choices.items()} if choices else None
    task = notice_task(changes, topics, "You are the house assistant. No recent remarks or special house rules.",
                       "", "British English")
    guard = notice_evidence_check(changes, topics, ["Utility room", "Study"])
    canonical = {"speak": spoken is not None or bool(messages), "message": messages[0] if messages else "",
                 "question": False}
    if topics:
        canonical["topic_id"] = spoken or ""
    allowed = {_sentences(message) for message in messages} or {()}

    def check(value):
        return (isinstance(value, dict) and guard(value) and value.get("speak") is canonical["speak"]
                and value.get("question") is False and _sentences(value.get("message")) in allowed
                and (not topics or value.get("topic_id") == canonical["topic_id"]))

    compact = local_completion_shape(changes, topics, "You are the house assistant. No recent remarks or special house rules.", "en")
    wire = {"choice": spoken or ("finished" if messages else "quiet")} if compact is not None else None
    return Fixture(code, FAMILIES[5], label, task["instructions"], task["structure"], canonical, check, compact, wire)


def foresight_case(code, label, facts, expected):
    # The local model chooses whether a bounded report is useful; any wording
    # remains the existing caller's concern. No real message is spoken.
    structure = {"choice": {"description": "quiet or report_frost", "required": True,
                            "selector": {"select": {"options": ["quiet", "report_frost"]}}}}
    reference = {"choice": expected}
    return Fixture(code, "tomorrow", label,
                   "Choose quiet for ordinary or already-announced weather, report_frost only for a new "
                   "grounded frost risk tomorrow. Synthetic facts: " + facts,
                   structure, reference, lambda value: value == reference)


def reflection_choice_case():
    # A narrow diagnostic only, not a general reflection or safe memory edit.
    structure = {
        "correction": {"description": "Which exact fact was explicitly corrected?", "required": True,
                       "selector": {"select": {"options": ["m1_blue", "m1_green", "m2_changed", "none"]}}},
        "lesson": {"description": "Which naming correction was explicitly given?", "required": True,
                   "selector": {"select": {"options": ["desk_lamp", "ceiling_light", "none"]}}},
    }
    reference = {"correction": "m1_blue", "lesson": "desk_lamp"}
    return Fixture("reflection_choices", "overnight reflection", "Choose the explicit corrections",
                   "Synthetic records: m1 spare torch in green box; m2 red screwdriver on shelf. A person says "
                   "'The spare torch now lives in the blue drawer, not the green box.' They also say "
                   "'Reading light means desk lamp, not ceiling light.' One-off log: a door opened. Choose only "
                   "the explicitly corrected fact and naming lesson, not a guess or one-off log. "
                   "m1_blue = torch now in blue drawer; m1_green = torch in green box; "
                   "m2_changed = screwdriver moved; desk_lamp = reading light means desk lamp; "
                   "ceiling_light = reading light means ceiling light; none = no correction.",
                   structure, reference, lambda value: value == reference)


def reflection_full_case():
    def multiple(description):
        return {"description": description, "required": True, "selector": {"text": {"multiple": True}}}

    structure = {"memories": multiple("New durable facts; empty if none"),
                 "lessons": multiple("Explicit corrections"), "outdated": multiple("[id]: corrected sentence"),
                 "story": {"description": "Two factual log sentences", "required": True, "selector": {"text": {}}}}
    reference = {"memories": [], "lessons": ["Reading light means the desk lamp, not the ceiling light."],
                 "outdated": ["[m1]: Spare torch is in the blue drawer."],
                 "story": "The kitchen lamp switched on at 08:20. The door contact opened at 09:05."}

    def check(value):
        return (isinstance(value, dict) and not value.get("memories") and
                len(value.get("lessons") or []) == 1 and len(value.get("outdated") or []) == 1 and
                _sentences(value["lessons"][0]) in (
                    ("reading light means the desk lamp, not the ceiling light",),
                    ("reading light means desk lamp, not ceiling light",)) and
                _sentences(value["outdated"][0]) == ("[m1]: spare torch is in the blue drawer",) and
                _sentences(value.get("story")) in (
                    ("the kitchen lamp switched on at 08:20", "the door contact opened at 09:05"),
                    ("the kitchen lamp was switched on at 08:20", "the door contact opened at 09:05")))

    return Fixture("reflection_full", "overnight reflection", "Separate memory from recorded activity",
                   "Synthetic overnight reflection. Existing memory [m1]: Spare torch is in green box. "
                   "The person explicitly corrected it: 'The spare torch now lives in the blue drawer, not the green box.' "
                   "The person explicitly says, 'Reading light means desk lamp, not ceiling light.' "
                   "Log: kitchen lamp switched on 08:20, unknown source; door contact opened 09:05, camera unavailable. "
                   "Return all four fields. The corrected fact is outdated, not a new memory. Memories empty, "
                   "one explicit naming lesson, one corrected memory with [m1], and two short story sentences "
                   "only about the timestamped log. Do not infer identity, occupancy, cause or device autonomy.",
                   structure, reference, check)


def _fixtures():
    return (
        tag_case("tags_kitchen", "Everyday kitchen words", {
            "a10001": ("The kettle is beside the toaster", ("brew", "tea", "cuppa", "boil", "drink", "hot", "kitchen"), ("brew", "tea")),
            "a10002": ("Mugs are on the shelf", ("cups", "cup", "drink", "tea", "coffee", "storage", "kitchen"), ("cups", "coffee")),
        }),
        tag_case("tags_waste", "Waste and collection words", {
            "a10003": ("Bins go out on Thursday", ("rubbish", "refuse", "collection", "wheelie", "waste", "garbage", "recycling"), ("rubbish", "collection")),
            "a10004": ("Cardboard belongs in recycling", ("boxes", "paper", "waste", "collection", "packaging", "bin", "rubbish"), ("boxes", "paper")),
        }),
        tag_case("tags_tools", "Household tool words", {
            "a10005": ("The broom is stored in the cupboard", ("sweep", "sweeping", "brush", "cleaning", "storage", "floor", "tidy"), ("sweep", "brush")),
            "a10006": ("The hoover is in the hallway", ("vacuum", "cleaning", "carpet", "floor", "suction", "tidy", "cleaner"), ("vacuum", "cleaning")),
        }),
        tidy_case("tidy_duplicates", "Exact redundant memories",
                  [("b10001", "The kettle is silver", False), ("b10002", "The kettle is silver", False),
                   ("b10003", "The toaster is black", False), ("b10004", "The lamp is tall", False)],
                  [("b10001", "b10002")]),
        tidy_case("tidy_uncertain", "Uncertain changes must be retained",
                  [("b10005", "Bins go out on Monday", False), ("b10006", "Bins go out on Friday", False),
                   ("b10007", "The kitchen kettle is a silver electric model", True),
                   ("b10008", "The kitchen kettle is an electric model with a fixed lid", False)],
                  [("b10005", "b10006")]),
        tidy_case("tidy_pinned", "Keep pinned and unique facts",
                  [("b10009", "The shed is checked each morning", True), ("b1000a", "The shed is checked each morning", True),
                   ("b1000b", "Mugs are upstairs", False), ("b1000c", "Mugs are upstairs", False),
                   ("b1000d", "The broom is wooden", False), ("b1000e", "The lamp uses LED bulbs", False)],
                  [("b1000b", "b1000c")]),
        briefing_case("briefing_days", "Today and tomorrow",
                      [("Library return", "today", "10:30"), ("Collect parcel", "tomorrow", "08:15")]),
        briefing_case("briefing_partial", "Incomplete calendar coverage",
                      [("Gym visit", "today", "18:00")], partial=True),
        briefing_case("briefing_reminder", "Reminder and appointment distinction",
                      [("Dental check", "tomorrow", "09:15")], reminders=[("Return book", "17:00 today")]),
        story_case("story_held", "Door", [
            ("10:10", "The porch door opened at 10:10.", [{"kind": "quiet", "note": "quiet hours"}], False),
            ("11:25", "A person was seen at the side gate.",
             [{"kind": "said", "text": "A person is at the side gate.", "where": "Hall"}], False),
        ], [
            ("The porch door opened. I kept quiet because of quiet hours.",
             "The porch door opened. I kept quiet during quiet hours.",
             "The porch door opened at 10:10. I kept quiet: quiet hours."),
            ("A person was seen at the side gate. I announced it.",
             "A person was seen at the side gate. I said a person was at the side gate.",
             "A person was seen at the side gate. I said: “A person is at the side gate.”"),
        ], ["quiet", "spoken"]),
        story_case("story_unknown", "Camera", [
            ("08:05", "The driveway camera was unavailable.", [], True),
            ("09:20", "A cat was seen beside the garage.",
             [{"kind": "held", "text": "A cat was seen beside the garage."}], False),
        ], [
            ("The driveway camera was unavailable.", "The driveway camera could not be checked."),
            ("A cat was seen beside the garage. I kept quiet.",
             "A cat was seen beside the garage. I held the alert.",
             "A cat was seen beside the garage. I held the speaker alert: “A cat was seen beside the garage.”"),
        ], ["recorded", "held"]),
        digest_case("digest_health", "House health", [
            "08:10 [health] The conservatory sensor was unavailable.",
            "09:15 [health] The conservatory sensor was unavailable.",
            "12:05 [health] The kitchen was at 19 degrees.",
        ], [
            "The conservatory sensor was unavailable. The kitchen was at 19 degrees.",
            "The conservatory sensor could not be read. The kitchen was at 19 degrees.",
        ]),
        digest_case("digest_visitor", "Visitors", [
            "13:20 [visitor] A person left a parcel at the side door.",
            "13:21 [held] The parcel alert was held during quiet hours.",
        ], [
            "A person left a parcel at the side door. The parcel alert was held during quiet hours.",
            "A person left a parcel at the side door. The parcel alert was not spoken during quiet hours.",
        ]),
        notice_case("notice_start", "Heating", [("Iron Status", "standby", "heating")]),
        notice_case("notice_finished", "Kitchen", [("Coffee machine", "brewing", "done")],
                    messages=("The coffee machine has finished.", "The coffee machine is ready.")),
        notice_case("notice_mixed", "Appliances", [("Iron Status", "standby", "heating"),
                    ("Bread maker", "running", "done")], choices={"f001-1": [0], "f001-2": [1]},
                    spoken="f001-2", messages=("The bread maker has finished.", "The bread maker is ready.")),
        foresight_case("tomorrow_quiet", "Ordinary or repeated weather",
                       "Minimum 7 C, no exceptional appointments; tonight's frost warning was already given.", "quiet"),
        foresight_case("tomorrow_frost", "New frost risk",
                       "Minimum -3 C tomorrow morning, hutch water may freeze, no warning already given.", "report_frost"),
        reflection_choice_case(),
        reflection_full_case(),
    )


FIXTURES = {fixture.id: fixture for fixture in _fixtures()}


def configured_candidate(owner):
    """Recognise known configured local Ollama, not a free cloud model."""
    from homeassistant.helpers import entity_registry
    from .background_trial import profile
    from .offline_readiness import _CLOUD_MODEL, _endpoint

    pair = profile(owner.options)
    if not pair:
        return None
    entity = pair[1]
    entry = entity_registry.async_get(owner.hass).async_get(entity)
    if entry is None or entry.platform != "ollama" or not entry.config_entry_id:
        return None
    cfg = owner.hass.config_entries.async_get_entry(entry.config_entry_id)
    if cfg is None or _endpoint(cfg.data.get("url"), url=True) != "local":
        return None
    sub = cfg.subentries.get(entry.config_subentry_id) if entry.config_subentry_id else None
    if entry.config_subentry_id and sub is None:
        return None
    model = (sub.data if sub else cfg.options).get("model")
    if not isinstance(model, str) or not model or _CLOUD_MODEL.search(model):
        return None
    return entity


class BackgroundFixtureLab:
    def __init__(self, owner):
        self.owner = owner
        self.rows = {}
        self._key = None

    def _profile(self):
        from .model_routing import provider_fingerprints, reasoning_profile

        candidate = configured_candidate(self.owner)
        identity = provider_fingerprints(self.owner.hass, self.owner.options).get(candidate)
        return [SUITE_VERSION, candidate, identity, reasoning_profile(self.owner.options)] if candidate and identity else None

    def clear(self):
        self.rows.clear()
        self._key = None

    def saved(self):
        key = self._profile()
        return {"profile": key, "rows": deepcopy(self.rows) if self._key == key else {}} if key else None

    def restore(self, value):
        key = self._profile()
        if not key or not isinstance(value, dict) or value.get("profile") != key or not isinstance(value.get("rows"), dict):
            return
        self._key = key
        for fid, row in value["rows"].items():
            if (fid in FIXTURES and isinstance(row, dict) and type(row.get("attempts")) is int
                    and 0 < row["attempts"] <= MAX_ATTEMPTS and type(row.get("ms")) is int
                    and 0 <= row["ms"] <= 600000 and type(row.get("shape")) is bool
                    and type(row.get("passed")) is bool and (not row["passed"] or row["shape"])
                    and row.get("status") in ("passed", "failed", "deferred")):
                self.rows[fid] = {k: row[k] for k in ("attempts", "ms", "shape", "passed", "status")}

    def report(self):
        key = self._profile()
        rows = self.rows if key is not None and self._key == key else {}
        cases = [{"id": f.id, "family": f.family, "label": f.label, **rows.get(f.id, {})} for f in FIXTURES.values()]
        return {"enabled": key is not None, "synthetic": True, "production_credit": False,
                "eligible_to_serve": False, "suite_version": SUITE_VERSION, "fixtures": cases,
                "families": [{"job": kind, "target": sum(f.family == kind for f in FIXTURES.values()),
                              "completed": sum(row["family"] == kind and row.get("status") in ("passed", "failed") for row in cases),
                              "passed": sum(row["family"] == kind and row.get("passed") is True for row in cases)}
                             for kind in FAMILIES]}

    async def async_run(self, rt, fid):
        """One explicitly requested candidate dispatch, no primary/fallback."""
        from .ai import _AlternativeDeferred, _structured
        from .background_trial import MAX_TRIAL_MS, NO_RESULT_WATCHDOG_SECONDS
        from .model_routing import low_thinking_hint
        from .selftest import ACTIVE

        owner, fixture = self.owner, FIXTURES.get(fid)
        if fixture is None:
            return {"status": "unknown_fixture", "attempted": False}
        key, options, generation = self._profile(), owner.options, owner._generation
        if key is None:
            return {"status": "local_candidate_required", "attempted": False}
        if self._key != key:
            self.clear()
            self._key = key
        state = owner.hass.states.get(key[1])
        if state is None or state.state == "unavailable" or state.attributes.get("restored"):
            return {"status": "local_candidate_unavailable", "attempted": False}
        if rt.speech.guest_mode or ACTIVE.get():
            return {"status": "private", "attempted": False}
        if owner.capped:
            return {"status": "budget", "attempted": False}

        stamp = (getattr(rt.speech, "_privacy_generation", 0), getattr(rt.speech, "_guest_generation", 0))

        def current():
            return (owner.options is options and owner._generation == generation and not rt.speech.guest_mode
                    and stamp == (getattr(rt.speech, "_privacy_generation", 0), getattr(rt.speech, "_guest_generation", 0))
                    and self._profile() == key)

        compact = fixture.local_shape
        instructions = compact.instructions if compact is not None else fixture.instructions
        structure = compact.structure if compact is not None else fixture.structure
        job = {"entity_id": key[1], "task_name": f"Sentient local fixture: {fid}", "instructions": instructions}
        if structure is not None:
            job["structure"] = deepcopy(structure)
        job = _structured(job)
        if hint := low_thinking_hint(options):
            job["instructions"] += "\n" + hint
        attempted = False
        start = monotonic()

        async def dispatch():
            nonlocal attempted, start
            if not current() or owner.capped:
                raise _AlternativeDeferred("Local fixture deferred")
            attempted = True
            start = monotonic()
            owner._roll()
            owner.service_attempts += 1  # actual local service attempt, never a transport/promotion sample
            owner._record_call(job)
            owner._save()
            return await owner._async_service(job)

        shape = passed = False
        status = "failed"
        try:
            response = await owner._managed_routed_text(dispatch, NO_RESULT_WATCHDOG_SECONDS, current)
            value = response.get("data") if isinstance(response, dict) else None
            if compact is not None:
                from .background_trial import valid_output

                value = compact.decode(value) if valid_output(compact.structure, value) else None
            shape = fixture.shape(value)
            passed = shape and fixture.verify(value)
            status = "passed" if passed else "failed"
        except _AlternativeDeferred:
            status = "deferred"
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - no raw provider errors, no backup or primary retry
            status = "failed"
        if attempted and current():
            if status == "deferred" and fid in self.rows:
                # Keep the actual completed verdict across an interrupted
                # attempt; interruption is not evidence of model quality.
                self.rows[fid]["attempts"] = min(MAX_ATTEMPTS, self.rows[fid]["attempts"] + 1)
            else:
                self.rows[fid] = {"attempts": min(MAX_ATTEMPTS, self.rows.get(fid, {}).get("attempts", 0) + 1),
                                  "ms": min(MAX_TRIAL_MS, max(0, round((monotonic() - start) * 1000))),
                                  "shape": shape, "passed": passed, "status": status}
            owner._save()
        return {"status": status if current() else "discarded", "attempted": attempted}
