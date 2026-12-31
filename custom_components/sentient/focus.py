"""Focused voice tools: give the voice only the Sentient tools that fit what was just asked.

A cheap model answers better and faster with a dozen tools than with forty, and the tools' descriptions are most of
what it reads each turn. Plain word matching, no AI. Memory, corrections, "why" and follow-ups are always included.
A plain device command ("turn the kitchen light off") gets only what a command can need, since Home Assistant's own
tools do the work; most chat gets the always-on ones, while strictly standalone simple chat needs even fewer; anything that doesn't clearly match a topic gets
every tool but the specialists (books, recipes, parties, rules…), which come in when their own words are said. The
topics picked for a conversation carry on to its next turn, so a bare "yes" or "the kitchen" still has the tools the
question before it needed, and a "yes" with nothing before it gets everything.
"""

from __future__ import annotations

from collections import OrderedDict
from contextvars import ContextVar
import re

# the words of the request being answered (set by the "with backup" agent)
current_request: ContextVar[str | None] = ContextVar("sentient_current_request", default=None)
# set while answering through the Alexa skill (the reply is what the Echo says)
via_alexa: ContextVar[bool] = ContextVar("sentient_via_alexa", default=False)
# what a tool asked of the turn it ran in — {"hand_off": "Starting the book."} ends the conversation with those words
# once something long (a story being read) carries on by itself, so nothing waits for a reply over the top of it
turn_flags: ContextVar[dict | None] = ContextVar("sentient_turn_flags", default=None)


def hand_off(say: str) -> None:
    """End this voice turn with just these words and stop listening: the speaker is about to be busy."""
    flags = turn_flags.get()
    if flags is not None:
        flags["hand_off"] = say

ALWAYS = {
    "sentient_security_event", "sentient_security_feedback",
    "sentient_session", "sentient_clarify", "sentient_incidents", "sentient_remember", "sentient_correction", "sentient_undo_last", "sentient_recall",
    "sentient_forget", "sentient_about_me", "sentient_why", "sentient_conversations", "sentient_follow_up", "sentient_accept_offer",
    "sentient_search", "sentient_ask_later", "sentient_self", "sentient_game", "sentient_game_set", "sentient_game_log",
    "sentient_history", "sentient_root_cause", "sentient_evidence", "sentient_alarm", "sentient_lists", "sentient_devices",
}

# 19 Dec (1.72): the tool descriptions, not the prompt, are most of what the voice reads — about 53,000 characters for
# every tool against 8,000 of instructions. So a turn is offered only what it can use.
# A plain device command is done by Home Assistant's own tools: Sentient adds only what such a turn can need (which
# one, is it on, put it back, a timed version, remember or correct).
COMMAND_TOOLS = {
    "sentient_session", "sentient_clarify", "sentient_devices", "sentient_undo_last", "sentient_correction",
    "sentient_remember", "sentient_recall", "sentient_alarm", "sentient_accept_offer",
}
# Tools no request can need unless it says their own words (a book, a recipe, a party, a rule…). Each one's topic
# below brings it in when those words are said; a request that matches no topic gets every tool but these.
SPECIALISTS = {
    "sentient_book", "sentient_recipe", "sentient_party", "sentient_plan", "sentient_ready_tonight",
    "sentient_make_rule", "sentient_create_automation", "sentient_review_automation", "sentient_edit_automation",
    "sentient_adopt_routine", "sentient_motion_lights", "sentient_scene", "sentient_holiday", "sentient_manual",
    "sentient_goal", "sentient_meters", "sentient_telegram", "sentient_shush", "sentient_quiet", "sentient_settings",
    "sentient_briefing", "sentient_tidy", "sentient_maintenance", "sentient_calendar_clashes", "sentient_security_audit",
    "sentient_night_watch", "sentient_ideas", "sentient_find_fault", "sentient_show_me",
}
# Chat that needs nothing of the house: a greeting, thanks, a joke, the time, a word or a sum.
CHAT = re.compile(
    r"^(?:(?:hi|hello|hey|hiya|thanks?|thank you|cheers|ta|good (?:afternoon|evening))(?:[, ]+\w+){0,2}"
    r"|how are you(?: doing| today)?|how'?s it going|what'?s up"
    r"|(?:ok |okay |so |and )?(?:(?:tell|give) me (?:a|another|one more) (?:joke|fact|riddle)"
    r"|(?:say|tell me) something (?:funny|interesting|nice)"
    r"|what time is it|what(?:'s| is) the (?:time|date)|what day is it|what(?:'s| is) today'?s date"
    r"|what(?:'s| is) \d.*|how (?:do you|to) (?:spell|say|pronounce) .+|what does \S.* mean|define .+"
    r"|what(?:'s| is) the capital of .+|how (?:far|tall|big|old|high|deep) is (?:the|a|an|mount|mt) .+))"
    r"[.!? ]*$",
    re.I)
GAME_TOOLS = {"sentient_game", "sentient_game_set", "sentient_game_log"}

# CHAT above is intentionally broad for normal focus, not proof that a request
# is independent of the house. Only exact, self-contained wording gets this
# smaller tool set; never arbitrary "what is..." or a riddle/game.
_CHAT_NUMBER = r"[+-]?\d{1,9}(?:\.\d{1,4})?"
_CHAT_NUMBER_WORD = (r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
                     r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)")
_CHAT_OPERAND = rf"(?:{_CHAT_NUMBER}|{_CHAT_NUMBER_WORD})"
SMALL_CHAT = re.compile(
    r"(?:tell me a joke|give me a joke|(?:say|tell me) something funny|"
    r"how (?:do you|to) spell [a-z]{1,35}|"
    rf"what(?:'s| is) {_CHAT_OPERAND} (?:plus|minus|times|multiplied by|divided by|[+*/×÷x-]) {_CHAT_OPERAND}|"
    rf"what(?:'s| is) {_CHAT_NUMBER}[+*/×÷-]{_CHAT_NUMBER})"
    r"[.!? ]*$", re.I)
SMALL_CHAT_TOOLS = {
    # Preserve the conversation policy, standing preferences, due social
    # follow-ups and the option to check an unsure answer. Other tools are
    # still advertised normally on the next explicit request.
    "sentient_session", "sentient_recall", "sentient_correction",
    "sentient_remember", "sentient_ask_later", "sentient_search",
}


def standalone_small_chat(text, *, log, session, meta, rt, available, language):
    """Reduce only an explicit English request with no evidence of an ongoing task."""
    if not text or not SMALL_CHAT.fullmatch(text.strip()) or not (language or "").lower().startswith("en"):
        return False
    if any(meta.get(key) for key in ("carried", "carry_kind", "overheard", "voice_id_block")):
        return False
    if log is not None:
        turns = [item for item in log.content if getattr(item, "role", "") != "system"]
        if (len(turns) != 1 or getattr(turns[0], "role", "") != "user"
                or getattr(turns[0], "content", None) != text):
            return False
    if session is not None and (session.turn > 1 or any(getattr(session, name, None) for name in (
            "pending", "question", "clarification", "correction", "follow_up_context", "resume_context", "resumed_from",
            "investigation", "request_evidence", "native_evidence"))):
        return False
    if ("sentient_game_set" in available or getattr(getattr(rt, "teacher", None), "lesson", None)
            or getattr(rt, "alarm_confirmations", None) or getattr(rt.speech, "_questions", None)):
        return False
    # A routine/alias may be literally named "Tell me a joke". Retain the old
    # route for every possible whole-word match, even if more than one fits.
    from .shortcuts import _norm

    want = _norm(text)
    if any(name and (f" {name} " in f" {want} " or f" {want} " in f" {name} ")
           for item in rt.shortcuts.items.values() for name in item.names()):
        return False
    return True

def compact_chat_context(standalone: bool, wanted: set[str]) -> bool:
    """Only the already-admitted compact chat route needs no device snapshot.

    The final wanted set includes any explicitly mentioned spot or active
    lesson. A known routine alias was excluded by standalone_small_chat.
    """
    return standalone and wanted <= SMALL_CHAT_TOOLS


PERSONAL_ZONE_REQUEST = (
    r"\b(?:remind|notify|alert|tell|let) me\b[^.!?]*\b(?:when|once|next time)\b[^.!?]*"
    r"\b(?:arriv(?:e|es|ing)|gets? (?:back )?(?:home|to|into|out of)|reach(?:es)?|enters?|"
    r"leav(?:e|es|ing)|departs?|exits?)\b"
)


def personal_zone_request(text: str | None) -> bool:
    return bool(re.search(PERSONAL_ZONE_REQUEST, text or "", re.I))


TOPICS: dict[str, tuple[re.Pattern, set[str]]] = {
    name: (re.compile(words, re.I), set(tools)) for name, words, tools in [
        ("cameras", r"camera|\bdoor|gate|garden|shed|drive|parcel|deliver|post\b|visitor|someone|anyone|\bwho\b|\bsee\b|"
                    r"look|\bbins?\b|rabbit|hutch|\bcats?\b|\bcars?\b|what was that|outside",
         ["sentient_look", "sentient_spot", "sentient_what_happened", "sentient_visitors", "sentient_timeline",
          "sentient_camera_activity"]),
        ("tidy", r"\btid(?:y|ied|ying)|\buntidy|\bmess(?:y|ed)?\b|clean(?:ed)? up|\bclutter",
         ["sentient_tidy"]),
        ("heating", r"warm|cold|heat|temperature|degrees|radiator|boiler|thermostat|energy|electric|power|cost|bill|usage",
         ["sentient_heating", "sentient_energy", "sentient_room_warming", "sentient_what_if"]),
        ("what_if", r"\bwhat (?:if|happens (?:if|when)|would (?:happen|it cost))\b|\bif (?:i|we) (?:turn|switch|leave|left|put|set)\b|"
                    r"\bhow (?:long|much|fast|quickly)\b[^.!?]*\b(?:warm|heat|cool|cost|get to|use|run)|\bcosts? to run\b|\bnormal\b|\bunusual\b",
         ["sentient_what_if", "sentient_heating", "sentient_energy"]),
        ("floors", r"upstairs|downstairs|\bfloors?\b|house (?:is )?empty|empty house|\b(?:any ?one|any ?body|no ?one|no ?body) "
                   r"(?:in|home|about|around|up)\b",
         ["sentient_floor_presence"]),
        ("music", r"\bmusic\b|\bsongs?\b|playlist|\bradio\b|spotify|\balbum|\bartist|\bput (?:some|on)\b|"
                  r"what'?s playing|\bplay (?:some|something|me)\b|(?:next|previous|skip (?:this|the)) (?:song|track)",
         ["sentient_music"]),
        ("holiday", r"holiday|vacation|going away|\bwe'?re back\b|\baway (?:until|till|for)\b",
         ["sentient_holiday"]),
        ("later", r"remind|przypomni|watch|keep an eye|tell me when|let me know|\bwake|alarm|appointment|later|tomorrow|tonight|"
                  r"\bin (?:a|an|\d+)\b|minutes?|hours?|cancel|o'?clock|\bat (?:\d{1,2}(?:[:.]\d{2})?|midnight|noon)\b|"
                  r"\bstill (?:open|on|running)\b|\bwhen (?:the|it|my)\b[^?]*\b(?:finish|finishes|done|stops|opens|closes)\b",
         ["sentient_watch", "sentient_watch_sequence", "sentient_remind", "sentient_watches", "sentient_cancel_watch", "sentient_dismiss_reminders", "sentient_alarm"]),
        ("personal", r"\bphones?\b|\bzones?\b|\blocation reminders?\b|"
                     r"\bremind\b[^.!?]*\b(?:arrive|get to|reach|enter)\b|"
                     r"\b(?:personal|imported|private|shared|household) memor|" + PERSONAL_ZONE_REQUEST,
         ["sentient_find_phone", "sentient_zone_reminder", "sentient_personal_memory", "sentient_shared_memory"]),
        ("telegram", r"\btelegram\b", ["sentient_telegram"]),
        ("security", r"\block|secure|\bopen|\bshut|closed|window|\bdoor|alarm|night watch|\bsafe\b",
         ["sentient_security", "sentient_night_watch", "sentient_house_check", "sentient_security_audit"]),
        ("batteries", r"batter(?:y|ies)|charge\b|running (?:low|out)",
         ["sentient_batteries"]),
        ("warnings", r"warning|storm|flood|gale|snow|ice\b|weather",
         ["sentient_warnings"]),
        ("email", r"e-?mails?|inbox|\bmail\b",
         ["sentient_email"]),
        ("calendar", r"calendar|clash|diary|appointment|meeting|double.?booked|busy (?:today|tomorrow)|what'?s on\b|"
                     r"(?:this|next) week|weekend|any plans|my plans|scheduled|\bwhen\b.*\bdeliver|\bdate\b",
         ["sentient_calendar", "sentient_calendar_clashes"]),
        ("routines", r"good ?night|morning|\bbed\b|routine|hoover|vacuum|party|disco|light show|scene|briefing|"
                     r"motion light|\brule\b|every time|whenever|automat|\btrigger (?:time|schedule)\b",
         ["sentient_routines", "sentient_adopt_routine", "sentient_forget_routine", "sentient_run_routine",
          "sentient_briefing", "sentient_party", "sentient_scene", "sentient_ready_tonight", "sentient_motion_lights", "sentient_make_rule",
          "sentient_create_automation", "sentient_review_automation", "sentient_edit_automation"]),
        # 22 Dec, live: "fade the lamp to off over the next 10 minutes" only reached the timers, so it was set to switch
        # off in ten minutes instead. A slow change is something to run or learn, not to schedule.
        ("skills", r"\bfad(?:e|es|ed|ing)\b|\bgradual(?:ly)?\b|\bslowly\b|\b(?:bit by bit|little by little)\b|"
                   r"\bover (?:the (?:next|course of) )?(?:a|an|\d+|[a-z]+(?:[- ][a-z]+)?) (?:seconds?|minutes?|hours?)\b|"
                   r"\b(?:learn|teach)\b|\bskills?\b|\b(?:work|figure) out how\b|\bstop (?:the|that|my|it)\b",
         ["sentient_learn_skill", "sentient_run_routine"]),
        ("teach", r"\bwatch (?:this|me|what)\b|\b(?:learn|teach)\b|\bshow(?:ing)? you\b|\bwatching\b",
         ["sentient_show_me"]),
        ("faults", r"\b(?:keeps?|kept) (?:on )?(?:going|dropping|disconnecting|losing|cutting)\b|\b(?:dropp(?:ing|ed)|goes|going|went) (?:off|offline|out)\b|"
                   r"\boffline\b|\bdisconnect|\bunavailable\b|\bfind out why\b|\b(?:changed|replaced|swapped|fixed|moved|restarted)\b",
         ["sentient_find_fault"]),
        ("ideas", r"\bideas?\b|\ballowed to do\b|\bdo (?:things )?(?:by|on) your ?(?:self|own)\b|\bsuggest|\brepair|\bfix(?:ed|ing)?\b|\bimprove|\bput (?:it|this|(?:that|the|my)(?: \w+){0,4}) back\b|\bput back\b|\bback (?:how|the way|as) it was\b|\bautomations? back\b|"
                  r"\bundo (?:it|this|that|the|my)\b|automation (?:doing|going|working|been)\b|"
                  r"what would you (?:change|do differently)|(?:worked out|learned|learnt) (?:anything|lately|about us)",
         ["sentient_ideas"]),
        ("quiet", r"quiet|shush|hush|stop (?:telling|saying|talking)|guests?|talk again|shut up",
         ["sentient_quiet", "sentient_shush"]),
        ("settings", r"\bsettings?\b|\bfeatures?\b|\boptions?\b|pop-?ups?|curiosity|instant answers|briefings?|"
                     r"(?:turn|switch) (?:on|off) (?:the |your )?(?:\w+ ){0,3}(?:checks?|watch(?:ing)?|answers?|questions?|"
                     r"reports?|summar(?:y|ies)|notifications?|alerts?|commands?|mode)\b|\bare you (?:still )?(?:set|allowed) to\b",
         ["sentient_settings"]),
        # 21 Dec: "Descaled the cattle today. Mark that off." (kettle misheard) ticked the to-do list and never
        # reached this tool, so the kettle stayed due. Descaling is always upkeep, and "mark that off" may be a job.
        ("maintenance", r"\bmaintenance\b|\bdescal(?:e|ed|es|ing)\b|\b(?:changed|replaced|cleaned|serviced)\b"
                        r"[^.!?]*\b(?:filter|purifier|kettle|machine)\b"
                        r"|\b(?:filter|service)\b[^.!?]*\b(?:due|overdue)\b"
                        r"|\b(?:mark|tick|cross)(?:ed)? (?:that|it|this) off\b",
         ["sentient_maintenance"]),
        ("manuals", r"manual|instructions|warranty|guarantee|receipt|filter|descale|model number|how do (?:i|you) (?:clean|reset|change|fit)",
         ["sentient_manual"]),
        ("goals", r"\bgoals?\b|\baim\b|target|use less|cut (?:down|back)|reduce|save (?:energy|money)|how are we doing|"
                  r"\bready (?:for|by|in time)\b|\bby (?:\d|noon|midday|midnight)|\bkeep (?:us|it|me|the (?:house|place|kids))\b|\bbudget\b|"
                  r"(?:under|below|more than|within) [£$€]?\d|\ba day\b",
         ["sentient_house_goal", "sentient_goal", "sentient_energy", "sentient_heating"]),
        ("meters", r"\bwater\b|\bgas\b|\bleak\b|burst|\bmeter\b|\bpipes?\b|\btaps?\b|\btoilet\b|\bheating (?:use|cost)\b",
         ["sentient_meters"]),
        ("books", r"\bbook|read (?:to me|me|my|the|some|for|it|on)|carry on (?:reading|with)|keep reading|chapter|audiobook|"
                  r"stor(?:y|ies)|bedtime|\bpause\b|\bresume\b|where (?:was i|were we|did we)|play (?:the|my|a)\b",
         ["sentient_book"]),
        ("recipes", r"recipe|cook|bake|make (?:the|a|some)|ingredients|next step|step|what'?s next|repeat that|for dinner|for tea",
         ["sentient_recipe"]),
        ("past", r"yesterday|last (?:mon|tues|wednes|thurs|fri|satur|sun)day|last week|days? ago|when did|"
                 r"what did (?:we|i|you)|what happened (?:on|yesterday|last)|\bon (?:mon|tues|wednes|thurs|fri|satur|sun)day\b",
         ["sentient_past_days", "sentient_timeline", "sentient_conversations"]),
        # questions about weeks and months of life at home (life.py)
        ("look_back", r"\blast (?:time|have|had|leave|left|use|used|run|ran|need|needed)\b|\b(?:did|have|has|was|were|had) (?:we|it|the [\w ]{1,40}?) (?:ever|last)\b|"
                      r"\ball (?:night|day)\b|\bmonths?\b|\b(?:this|last) (?:year|winter|summer|spring|autumn)\b|\bweeks?\b|"
                      r"\bdifferent\b|\bcompared? (?:to|with)\b|\bbill\b|\bjump(?:ed)?\b|\bthis time last\b",
         ["sentient_look_back"]),
        ("plans", r"get (?:the )?(?:house|home|place|everything) ready|ready for|film night|movie night|going away|"
                  r"sort (?:the house|the place|everything) out|set (?:the house |things )?up for|\bplan\b|bedtime for everyone|"
                  r"sorted for (?:the night|tonight)",
         ["sentient_plan", "sentient_ready_tonight"]),
        ("house", r"\bhouse\b|\bhome\b|\bsystems?\b|everything (?:working|running)|are you running|happen|while i was|today|this week|check|anything|how'?s|status|announce|"
                  r"tell (?:the|every)|learn|(?:get|got|gets|come|came|comes) (?:back|in)\b|arriv|\bleft (?:home|the house|for|at)\b|went out|go(?:ne)? out",
         ["sentient_house_check", "sentient_weekly_report", "sentient_timeline", "sentient_announce",
          "sentient_what_happened"]),
    ]
}


def camera_inspection(text: str, *, named_spot: bool = False) -> bool:
    """Identify a direct visual check independently of optional tool focusing."""
    return (not schedule_request(text) and not history_request(text)
            and bool(re.search(r"\b(?:camera|see|look|check|visible)\b", text, re.I))
            and (named_spot or bool(re.search(r"\b(?:camera|door|gate|garden|shed|drive(?:way)?|porch|parcel)\b",
                                              text, re.I))))


def schedule_request(text: str) -> bool:
    """When a request concerns a date on someone's calendar, use live facts."""
    return bool(TOPICS["calendar"][0].search(text) or re.search(
        r"\b(?:delivery|appointment|meeting|event)\b.*\b(?:today|tomorrow|date|due|scheduled|advance)\b"
        r"|\b(?:today|tomorrow|date|due|scheduled|advance)\b.*\b(?:delivery|appointment|meeting|event)\b",
        text, re.I))


def history_request(text: str) -> bool:
    """Use passive historical context for retrospective requests only."""
    return bool(TOPICS["past"][0].search(text) or re.search(r"\b(?:earlier|previously|recently|last time)\b", text, re.I))


def future_device_request(text: str | None) -> bool:
    """Recognise explicit timed device commands for routing and fallback safety."""
    text = (text or "").strip()
    if re.match(r"(?:what|when|which|how|kiedy|jak|o której|quand|à quelle|wann|wie)\b", text, re.I):
        return False
    command = re.search(
        r"\b(?:turn|switch|set|dim|brighten|start|stop|włącz|wyłącz|ustaw|przyciemnij|"
        r"allume|éteins|règle|schalte|stelle)\b", text, re.I)
    # Match the whole clock before the word boundary, including 21:00 and 9pm.
    # A level such as "at 20 degrees" or "at 10%" isn't a time.
    clock = r"(?:[01]?\d|2[0-3])(?:[:.][0-5]\d)?(?:\s?[ap]\.?m\.?)?(?!\s*(?:%|°|degrees?\b|per ?cent\b))"
    future = re.search(
        rf"\b(?:at (?:{clock}|midnight|noon)|"
        r"in (?:\d+|[a-z]+(?:[- ][a-z]+){0,2}) (?:minutes?|hours?)|"
        r"tomorrow|tonight|every (?:day|night|morning)|"
        rf"o (?:godzinie )?{clock}|za \d+ (?:minut|godzin)\w*|jutro|dziś wieczorem|"
        rf"à {clock}|dans \d+ minutes?|demain|ce soir|um {clock}|morgen|heute abend)\b", text, re.I)
    reminder = re.search(r"\b(?:remind|reminders?|przypomnij|rappelle|erinnere|if|jeśli|si)\b", text, re.I)
    return bool(command and future and not reminder)


# A reply that agrees to what was just offered, even with more words after it ("Yes, check for me please").
AGREEING = re.compile(r"^\s*(?:yes|yeah|yep|yup|ok(?:ay)?|sure|alright|all right|please do|go on|go ahead|do (?:it|that))\b", re.I)


class Focus:
    """Remembers each conversation's last topics, so short follow-ups keep their tools."""

    def __init__(self) -> None:
        self._last: OrderedDict[str, set[str]] = OrderedDict()

    def tools_for(self, text: str | None, conversation_id: str | None = None,
                  available: "set[str] | None" = None, *, standalone_chat: bool = False) -> set[str] | None:
        """The tool names to offer, or None for every tool.

        Given the names of the tools there are (``available``), a request that matches no topic gets every one of
        them but the specialists, ordinary chat gets the always-on ones, and a story game in play keeps its tools.
        The API can additionally identify a proven standalone simple chat request; those get only its essentials.
        """
        wanted = self._wanted(text, conversation_id, standalone_chat=standalone_chat)
        if available is None:
            return None if wanted is _UNMATCHED else wanted
        if wanted is _UNMATCHED:
            wanted = set(available) - SPECIALISTS
        if wanted is not None and "sentient_game_set" in available:
            wanted = set(wanted) | GAME_TOOLS  # a game is on: "turn left" or "stop the game" still reaches it
        return wanted

    def _wanted(self, text: str | None, conversation_id: str | None, *, standalone_chat: bool = False):
        if not text:
            return None
        topics = {name for name, (words, _tools) in TOPICS.items() if words.search(text)}
        if schedule_request(text):
            topics.add("calendar")
        before = self._last.get(conversation_id or "", set())
        # Multi-system investigations need tools outside the first keyword hit.
        # Prefer completeness to a smaller model prompt for these requests.
        investigating = bool(re.search(
            r"\b(why|investigat\w*|diagnos\w*|figure out|work out|find out|what caused|not working|stopped working)\b",
            text, re.I))
        if investigating and len(topics) >= 2:
            return None
        from .followups import classify
        from .sessions import COMMAND, YES

        reference = bool(classify(text) or YES.fullmatch(text.strip()) or AGREEING.match(text))
        if not topics and not (before and (reference or investigating)):
            if reference:
                return None  # a bare "yes" with nothing remembered before it: it could be to anything, so everything
            if COMMAND.search(text):
                return set(COMMAND_TOOLS)  # "turn the kitchen light off": Home Assistant's own tools do that
            if standalone_chat and not before and SMALL_CHAT.fullmatch(text.strip()):
                return set(SMALL_CHAT_TOOLS)
            if CHAT.search(text.strip()):
                return set(ALWAYS)  # "tell me a joke": nothing of the house is needed
            return _UNMATCHED  # nothing clearly matched: don't guess, offer everything but the specialists
        if conversation_id:
            self._last[conversation_id] = (topics | before) if reference else (topics or before)
            self._last.move_to_end(conversation_id)
            while len(self._last) > 200:
                self._last.popitem(last=False)
        names = set(ALWAYS)
        # Retain earlier evidence routes for short references, not for a new fully named topic.
        routes = (topics | before) if reference or investigating else topics
        for name in routes:
            names |= TOPICS[name][1]
        if investigating or re.search(r"\b(?:yesterday|earlier|last night|what happened|when did)\b", text, re.I):
            names.update(("sentient_evidence", "sentient_why", "sentient_history", "sentient_root_cause"))
        return names


_UNMATCHED = object()  # a request no topic matched
