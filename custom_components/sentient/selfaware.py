"""Self-awareness: what Sentient can do right now, and how well its own behaviour is going down.

Everything here comes from records Sentient already keeps — the timeline (what was said, held back,
done), speaker delivery results, thumbs up/down, hushes, the AI meter and past conversations. No AI.
Every finding carries the numbers it rests on, so "have you been annoying us?" gets an answer it
can justify. A short self-check runs each night; with self-adjusting on, a kind of remark that keeps
being thumbed down or hushed is quietened through the same feedback the page's thumbs use (it fades
again over time). Nothing to do with safety, security or control is ever changed.
"""

from __future__ import annotations

import logging

from collections import Counter, defaultdict
from datetime import timedelta
import re
from typing import Any, Callable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import CONF_SELF_ADJUST, CONF_SELF_CHECK

DAYS = 7
SPEAKER_MIN_TRIES = 3
SPEAKER_BAD = 0.3  # three in ten failing
CHATTY_MIN = 3  # remarks of one kind before it can be "too much"
REPEATED_QUESTION = 3
_WORDS = re.compile(r"[a-z0-9']+")
FAILURES_MIN = 3  # this many failures of one kind in a day is a pattern worth saying
DOWN_FOR = timedelta(minutes=10)  # a restart or a tablet waking up isn't "unavailable"


def _down(st) -> bool:
    """Unavailable for a while, not just for the moment after a restart."""
    return st.state == "unavailable" and dt_util.utcnow() - st.last_changed >= DOWN_FOR


TRIVIAL = re.compile(r"\b(?:what(?:'s| is)? the time|what time|time is it|what(?:'s| is)? the date|what day|today's date)\b", re.I)
# remarks that are about safety or someone asking: never quietened, never counted as "chatty"
NEVER_QUIETEN = ("critical", "security", "alarm", "alexa:", "reply", "watch", "remind", "announce:")


def _kind(source: str | None) -> str:
    """'offer:Heating on' -> 'offer: Heating on', 'notice' -> 'remarks'."""
    s = str(source or "other")
    return {"notice": "remarks", "left_open": "left-open reminders"}.get(s, s.replace(":", ": ", 1))


def _key(text: str) -> str:
    return " ".join(w for w in _WORDS.findall(text.lower()) if len(w) > 2)


# a question, not a request to do something (the self-test asks these, so nothing may be switched)
QUESTION_START = re.compile(r"^\s*(what|what's|whats|when|where|who|how|is|are|was|were|has|have|did|does|do|which|will)\b", re.I)
DOES_SOMETHING = re.compile(
    r"\b(turn|switch|set|start|stop|play|pause|arm|disarm|put|add|remind|cancel|call|send|read|make|change|unlock|lock|"
    r"open|close|remember|forget|tell \w+ to|announce|dim|brighten)\b", re.I)
ANSWERED_BADLY = re.compile(
    r"\b(i can(?:no|')t|i(?:'m| am) (?:not able|unable|sorry)|i don(?:'|)t (?:know|have)|no access|something went wrong|"
    r"error|try again)\b", re.I)


# someone checking Sentient works ("…saying this is a test"): never a habit worth a suggestion
TEST_PHRASE = re.compile(r"\b(?:this is (?:just )?a test|a test (?:of|message)|test message|test run|testing)\b", re.I)


def is_question(text: str) -> bool:
    return bool(QUESTION_START.search(text)) and not DOES_SOMETHING.search(text)


def asked_often(rt: Any, days: float = DAYS, top: int = 3) -> list[tuple[str, int]]:
    """Questions asked again and again this week: [(an example, times)], the time and date left out."""
    asked: Counter[str] = Counter()
    examples: dict[str, str] = {}
    conv = getattr(rt, "conversations", None)
    for ep in (conv.recent(hours=days * 24, limit=500) if conv else []):
        first = next((t["text"] for t in ep.get("turns", []) if t["who"] == "them"), "")
        if TRIVIAL.search(first):
            continue  # the time or the date: of course people ask the speaker that
        if TEST_PHRASE.search(first) or (DOES_SOMETHING.search(first) and not QUESTION_START.search(first)):
            continue  # a command, or someone testing: not a question that wants an answer on a screen
        if (k := _key(first)) and len(k.split()) >= 2:
            asked[k] += 1
            examples.setdefault(k, first)
    return [(examples[k], n) for k, n in asked.most_common(top) if n >= REPEATED_QUESTION]


_LOGGER = logging.getLogger(__name__)


class SelfAware:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self.last: dict[str, Any] | None = None
        self._unsub = None
        self._cache: tuple[Any, dict[str, Any]] | None = None
        self._cache_faults: list[tuple[Any, Any]] = []  # the faults health listed when it was worked out
        self._refreshing = False

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_SELF_CHECK, True))

    async def async_start(self) -> None:
        self._unsub = async_track_time_change(self.hass, self._nightly, hour=4, minute=45, second=0)

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None

    @callback
    def _nightly(self, _now) -> None:
        if not self.enabled:
            return
        report = self.check()
        rt = self._rt()
        if rt is None:
            return
        adjusted = self._adjust(report) if self.options.get(CONF_SELF_ADJUST) else []
        report["adjusted"] = adjusted
        self.last = report
        if report["findings"]:
            rt.timeline.add("mind", f"Self-check: {len(report['findings'])} thing{'s' if len(report['findings']) > 1 else ''} noticed about itself",
                            "; ".join(f["text"] for f in report["findings"][:3]))
        for f in report["findings"]:
            if f["kind"] == "failing":  # a part of it isn't working: a health problem (to phones, if chosen)
                rt.timeline.add("health", f["text"], "self-check")
        if (proposals := getattr(rt, "proposals", None)) is not None:
            for p in proposals.refresh(report["findings"]):
                rt.timeline.add("mind", f"Something I'd change: {p['change'][0].lower()}{p['change'][1:]}?",
                                f"because {p['because'][0].lower()}{p['because'][1:]} — say yes or no on the Mind page")

    # ----- the check ---------------------------------------------------------------------
    def check(self, days: float = DAYS) -> dict[str, Any]:
        rt = self._rt()
        if rt is None:
            return {"findings": [], "numbers": {}}
        items = rt.timeline.since(hours=days * 24, limit=2000)
        said = [i for i in items if i["kind"] == "said"]
        held = [i for i in items if i["kind"] == "held"]
        findings: list[dict[str, Any]] = []

        # 1. which kinds of remark were said, and how they went down
        by_kind = Counter(_kind(i.get("source")) for i in said)
        hushes = [i for i in items if i["kind"] == "mode" and str(i.get("text", "")).startswith("Hushed")]
        hushed_after: Counter[str] = Counter()
        if hushes:
            said_at = [(dt_util.parse_datetime(s["time"]), s) for s in said]  # each time read once, not once per hush
            for h in hushes:
                ht = dt_util.parse_datetime(h["time"])
                before = [s for t, s in said_at if ht and t and timedelta(0) <= ht - t <= timedelta(minutes=3)]
                if before:
                    hushed_after[_kind(before[0].get("source"))] += 1
        thumbs_down: Counter[str] = Counter()
        fb = getattr(rt, "feedback", None)
        if fb is not None:
            for row in fb.listing():
                if "thumbs down" in " ".join(row.get("why") or []):
                    thumbs_down[row["name"]] += 1
        for kind, n in by_kind.most_common():
            if n < CHATTY_MIN or any(kind.startswith(p.rstrip(":")) for p in NEVER_QUIETEN):
                continue
            pushback = hushed_after[kind]
            if pushback >= 2 or (pushback and n >= 8):
                findings.append({
                    "kind": "chatty", "about": kind,
                    "text": f"I may be saying too many {kind}: {n} in {int(days)} days, and the house was hushed straight after {pushback} of them",
                    "evidence": {"said": n, "hushed_right_after": pushback, "days": days},
                })
        repeats = Counter(_key(i["text"]) for i in said if i.get("source") == "notice")
        same_day = Counter((_key(i["text"]), str(i.get("time") or "")[:10]) for i in said if i.get("source") == "notice")
        for text_key, n in repeats.items():
            # once a day (the kettle finishing each morning) is just the day happening; flag it only when it comes
            # round more than daily on average, or three times or more in one day
            busiest = max((c for (k, _d), c in same_day.items() if k == text_key), default=0)
            if text_key and n >= 3 and (n > max(days, 1) * 1.5 or busiest >= 3):
                example = next(i["text"] for i in said if _key(i["text"]) == text_key)
                findings.append({
                    "kind": "repeat", "about": "remarks",
                    "text": f"I said “{example}” {n} times in {int(days)} days — that may be more often than it's worth",
                    "evidence": {"times": n, "days": days},
                })

        # 2. speakers that keep failing
        tries: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for i in said:
            for d in i.get("deliveries") or []:
                tries[d["entity_id"]][0] += 1
                if d.get("status") not in ("accepted", "delivered", "spoken", "ok"):
                    tries[d["entity_id"]][1] += 1
        speakers = {}
        for eid, (n, bad) in tries.items():
            st = self.hass.states.get(eid)
            name = st.name if st else eid
            speakers[name] = {"tries": n, "failed": bad}
            if n >= SPEAKER_MIN_TRIES and bad / n >= SPEAKER_BAD:
                findings.append({
                    "kind": "speaker", "about": name,
                    "text": f"{name} isn't reliable for announcements: {bad} of the last {n} failed",
                    "evidence": {"tries": n, "failed": bad},
                })

        for eid, n in getattr(rt.speech, "silent_runs", {}).items():
            if n >= 3 and (st := self.hass.states.get(eid)) is not None and st.state != "unavailable":
                findings.append({
                    "kind": "speaker", "about": st.name,
                    "text": f"{st.name} took the last {n} announcements but showed no sign of playing them — worth a test by voice",
                    "evidence": {"silent_runs": n},
                })

        # 3. things held back a lot (quiet hours, hush…), and why
        held_why = Counter(str(i.get("reason") or "").split(":")[0] for i in held)
        if held and len(held) >= max(5, len(said)):
            top, n = held_why.most_common(1)[0]
            findings.append({
                "kind": "held", "about": top,
                "text": f"More was held back than said: {len(held)} held, mostly for {top.replace('_', ' ')} ({n}), against {len(said)} said",
                "evidence": {"held": len(held), "said": len(said), "top_reason": top},
            })

        # 4. the same question asked again and again — maybe it should be easier to find
        for example, n in asked_often(rt, days):
            findings.append({
                "kind": "question", "about": example,
                "text": f"I've been asked “{example}” {n} times — it might be worth putting in the morning briefing or on a screen",
                "evidence": {"times": n, "days": days},
            })

        # 5. its own parts failing (said once a day, and on the phone if health problems go there)
        day_ago = dt_util.utcnow() - timedelta(days=1)
        fell_back = [i for i in items if i["kind"] == "health" and i["text"].startswith("Voice answered by the backup agent")
                     and dt_util.parse_datetime(i["time"]) >= day_ago]
        if len(fell_back) >= FAILURES_MIN:
            findings.append({"kind": "failing", "about": "voice", "text": (
                f"The AI didn't answer {len(fell_back)} times in the last day, so the basic voice agent answered instead — "
                "check the AI agent in Settings, or the setup doctor"), "evidence": {"times": len(fell_back)}})
        reading = [r for r in getattr(rt.speech, "reading_fallbacks", []) if r[0] >= day_ago]
        if len(reading) >= FAILURES_MIN:
            findings.append({"kind": "failing", "about": "reading voice", "text": (
                f"The reading voice failed {len(reading)} times in the last day and I read in the usual voice instead — "
                "it may be slow or not work on that speaker"), "evidence": {"times": len(reading)}})
        if errors := self._errors_today():
            top, n = errors
            findings.append({"kind": "failing", "about": "errors", "text": (
                f"Something in me logged {n} error{'s' if n > 1 else ''} in the last day — most often: {top[:140]}"),
                "evidence": {"errors": n}})

        # 6. things it keeps asking about and always gets a yes
        if (trust := getattr(rt, "trust", None)) is not None:
            findings.extend(trust.findings())

        # 7. the AI
        ai = rt.ai.describe()
        week = list((ai.get("last_7_days") or {}).values())
        if ai.get("failed_today", 0) >= 3:
            findings.append({"kind": "ai", "about": "ai", "text": f"The AI has failed {ai['failed_today']} times today, so I've used plain words more",
                             "evidence": {"failed_today": ai["failed_today"]}})
        if ai.get("limit") and week and max(week) >= ai["limit"]:
            findings.append({"kind": "ai", "about": "limit", "text": f"I ran out of AI calls on at least one day this week (limit {ai['limit']}) — the limit could be raised in Settings → Mind",
                             "evidence": {"busiest_day": max(week), "limit": ai["limit"]}})

        return {
            "time": dt_util.utcnow().isoformat(), "days": days, "findings": findings,
            "numbers": {
                "said": len(said), "held": len(held), "held_why": dict(held_why.most_common(5)),
                "said_by_kind": dict(by_kind.most_common(8)), "hushed_right_after": dict(hushed_after),
                "thumbs_down": sum(thumbs_down.values()), "speakers": speakers,
                "ai_today": ai.get("today"), "ai_failed_today": ai.get("failed_today"), "ai_usually": ai.get("average_per_day"),
            },
        }

    def _adjust(self, report: dict[str, Any]) -> list[str]:
        """Quieten remark kinds the house keeps hushing — the same way three thumbs down would. Fades by itself."""
        rt = self._rt()
        fb = getattr(rt, "feedback", None) if rt else None
        done = []
        if fb is None:
            return done
        for f in report["findings"]:
            if f["kind"] != "chatty":
                continue
            source = f["about"].replace(": ", ":", 1)
            source = {"remarks": "notice", "left-open reminders": "left_open"}.get(source, source)
            if not fb.quietenable(source):
                continue
            fb.record(f"source:{source}", 1.0, "self-check: hushed straight after too often")
            done.append(f"Quietened {f['about']} a little")
        if done:
            fb._save()
            rt.timeline.add("mind", "Adjusted itself", "; ".join(done))
        return done

    def _errors_today(self) -> tuple[str, int] | None:
        """Errors Sentient itself logged in the last day (from Home Assistant's own log), most common first."""
        try:
            from homeassistant.components.system_log import DATA_SYSTEM_LOG

            handler = self.hass.data.get(DATA_SYSTEM_LOG)
            records = list(handler.records.values()) if handler is not None else []
        except Exception:  # noqa: BLE001 - the system log isn't loaded
            return None
        since = (dt_util.utcnow() - timedelta(days=1)).timestamp()
        mine = [r for r in records if str(getattr(r, "name", "")).startswith("custom_components.sentient")
                and getattr(r, "level", "") in ("ERROR", "CRITICAL") and getattr(r, "timestamp", 0) >= since]
        if not mine:
            return None
        mine.sort(key=lambda r: getattr(r, "count", 1), reverse=True)
        return str(list(mine[0].message)[0]), sum(getattr(r, "count", 1) for r in mine)

    @callback
    def voice_fell_back(self, why: str) -> None:
        """The voice had to use the basic agent: after a few in an hour, say so straight away (once in six hours)."""
        now = dt_util.utcnow()
        self._fallbacks = [t for t in getattr(self, "_fallbacks", []) if now - t < timedelta(hours=1)] + [now]
        last = getattr(self, "_fallback_told", None)
        if len(self._fallbacks) >= FAILURES_MIN and (last is None or now - last > timedelta(hours=6)):
            self._fallback_told = now
            if (rt := self._rt()) is not None:
                rt.timeline.add("health", f"The AI hasn't answered {len(self._fallbacks)} times in the last hour",
                                f"the basic voice agent answered instead; last reason: {why[:120]}")

    def summary(self, fresh: bool = True) -> dict[str, Any]:
        """For the Mind page: status now and the self-check (kept for five minutes). With fresh=False (the Mind
        sensor), an out-of-date check is never run during the sensor's update: the last one is shown (or just the
        status), and a new one is worked out straight after, outside the update."""
        now = dt_util.utcnow()
        faults = self._faults()
        # health has its say soon after a restart: "everything online" mustn't outlive it
        if self._cache and now - self._cache[0] < timedelta(minutes=5) and faults == self._cache_faults:
            return self._cache[1]
        if not fresh:
            if not self._refreshing:
                self._refreshing = True
                self.hass.loop.call_soon(self._refresh)
            return self._cache[1] if self._cache else {"status": [], "enabled": self.enabled}  # status reads a day too
        out: dict[str, Any] = {"status": self.status(), "enabled": self.enabled}
        if self.enabled:
            report = self.check()
            out["findings"] = [{"text": f["text"], "kind": f["kind"]} for f in report["findings"]]
            out["numbers"] = {k: report["numbers"][k] for k in ("said", "held", "thumbs_down")}
            out["adjusted"] = (self.last or {}).get("adjusted") or []
        self._cache, self._cache_faults = (now, out), faults
        return out

    def _faults(self) -> list[tuple[Any, Any]]:
        health = getattr(self._rt(), "health", None)
        return [(i.get("kind"), i.get("name")) for i in getattr(health, "issues", None) or []]

    def _refresh(self) -> None:
        self._refreshing = False
        try:
            self._cache = None
            self.summary()
        except Exception:  # noqa: BLE001 - shown again next time
            _LOGGER.debug("Self-check refresh failed", exc_info=True)

    # ----- what it can do right now --------------------------------------------------------
    def status(self) -> list[dict[str, str]]:
        rt = self._rt()
        if rt is None:
            return []
        out: list[dict[str, str]] = []
        add = lambda name, state, why="": out.append({"name": name, "status": state, "why": why})  # noqa: E731
        opts = rt.options
        # talking
        if rt.speech.hushed():
            add("Speaking", "limited", "hushed for now")
        elif rt.speech.quiet_now():
            add("Speaking", "limited", "quiet hours: only important things are said")
        elif rt.speech.guest_mode:
            add("Speaking", "limited", "guest mode: nothing personal")
        else:
            add("Speaking", "ok")
        bad = [n for n, s in (self.check(days=1)["numbers"]["speakers"]).items() if s["tries"] >= 2 and s["failed"] >= s["tries"] / 2]
        speakers = opts.get("speakers") or []
        gone = [st.name for e in speakers if (st := self.hass.states.get(e)) is not None and _down(st)]
        if gone or bad:
            add("Speakers", "limited", "; ".join(filter(None, [
                f"offline: {', '.join(gone)}" if gone else "", f"failing today: {', '.join(bad)}" if bad else ""])))
        else:
            add("Speakers", "ok", f"{len(speakers)} to speak on")
        # thinking
        ai = rt.ai
        if ai.failing:
            add("AI", "limited", f"not answering ({(ai.last_error or '')[:80]}) — plain words for now")
        elif ai.capped:
            add("AI", "limited", f"today's {ai.limit} calls are used up — plain words until midnight")
        else:
            add("AI", "ok", f"{ai.used} of {ai.limit} calls used today" if ai.limit else f"{ai.used} calls today")
        over = [k for k, v in ai.budgets().items() if v["used"] >= v["cap"]]
        if over:
            add("AI budgets", "limited", "used up today: " + ", ".join(over))
        # looking
        ignored = set(opts.get("health_ignore") or [])
        from .cameras import cameras as real_cameras

        cams = [st for st in real_cameras(self.hass, opts) if st.entity_id not in ignored]
        dark = [st.name for st in cams if _down(st)]
        if not cams:
            add("Cameras", "off", "no cameras")
        elif ai.failing or ai.capped:
            add("Cameras", "limited", "I can see detections but can't describe pictures while the AI is limited")
        elif dark:
            add("Cameras", "limited", f"unavailable: {', '.join(dark)}")
        else:
            add("Cameras", "ok", f"{len(cams)} cameras")
        # remembering, acting
        add("Memory", "ok", f"{len(rt.memory.items)} things remembered")
        never = opts.get("never_entities") or []
        add("Acting", "ok" if not opts.get("guarded_control") else "limited",
            ("guarded: actions are checked first" if opts.get("guarded_control") else "can switch things when asked")
            + (f"; {len(never)} on the never-touch list" if never else ""))
        health = rt.health.issues
        if health:
            # failed self-test questions have a card of their own on this page; here, how many is enough
            wrong = sum(i["kind"] == "selftest" for i in health)
            told = [text for i, text in zip(health, rt.health.describe(), strict=True) if i["kind"] != "selftest"][:4]
            if wrong:
                told.append(f"{wrong} self-test question{'s' if wrong != 1 else ''} answered wrongly")
            add("House health", "limited", "; ".join(told))
        else:
            add("House health", "ok", "everything online")
        return out
