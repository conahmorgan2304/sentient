"""What it got wrong and can't put right itself, written up for whoever looks after Sentient.

The reliability log notes every voice turn that went wrong. Some a setting, a correction or a learned skill can answer.
The rest need a change to a script, an automation or Sentient's own code, and until now that meant somebody reading the
log and working backwards. Once a night, when the house is quiet, this takes the fault that has gone wrong most:

1. **Tries it again.** A plain question is asked once more, the way the self-test asks (nothing can be switched, and
   it isn't logged as a person talking). If it's answered properly now, that's noted and there's nothing to write up.
2. **Writes it up.** The evidence is what was recorded: what was asked, what was said, the tools used and what they
   returned. Only the fault type, counts, retry outcome and Sentient source are given to the AI Task.
   It suggests a cause, a change and a test. Its answer is checked: a file that
   doesn't exist, or code that isn't valid, is marked as such.
3. **Keeps it on the Mind page** to copy, or dismiss. Nothing is changed automatically. The same fault
   isn't written up twice; one that comes back after a new version is reopened with what happened since.

Setting "Write up what it can't fix" (Settings → Mind, on by default; it needs the reliability log). At most one
write-up and one repeated question at each background look. An optional local-first draft (AI looks, off by default)
uses the confirmed zero-estimate alternative; it can fall back once to the ordinary AI if unsupported or unsuccessful.
Local drafts are untried suggestions and never establish a real cause by themselves. Turning off write-ups deletes
all reports. Turning off only local-first drafts keeps existing reports, labelled as drafts. Kept for 60 days.
"""
from __future__ import annotations

import ast
from collections.abc import Callable
from datetime import timedelta
import hashlib
import json
import logging
from pathlib import Path
import re
import textwrap
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_AI_TASK_ENTITY, CONF_SMART_AI, DOMAIN
from .evidence import sensitive_reading

_LOGGER = logging.getLogger(__name__)

CONF_WRITE_UPS = "write_ups"
KEEP = timedelta(days=60)
MOST = 12
SOURCE_MAX = 9000  # characters of code the AI is shown
HERE = Path(__file__).parent
WEIGHT = {"claimed_done": 4, "wrong_state": 4, "action_failed": 3, "unverified": 2, "no_evidence": 2, "unanswered": 2,
          "offered_impossible": 2, "tool_failed": 2}
ENOUGH = 4  # one false "done", or two of most others
_QUESTION = re.compile(r"^(?:(?:hey|ok|okay|and|so|please)[, ]+)*(?:what|which|who|whose|when|where|why|how|is|are|was|were|did|"
                       r"does|do we|has|have|had)\b", re.I)
_COMMAND = re.compile(r"\b(?:turn|switch|set|start|stop|open|close|lock|unlock|arm|disarm|play|pause|dim|brighten|show|put|"
                      r"remind|remember|forget|cancel|add|delete|remove|announce|tell|send|run|activate|mark|you (?:can|could|please))\b", re.I)
_VARIES = re.compile(r"\b(?:[a-z_]+\.[a-z0-9_]+|\d[\d:.,]*)\b|['\"“”][^'\"“”]*['\"“”]")

STRUCTURE = {
    "cause": {"selector": {"text": {"multiline": True}}, "required": True,
              "description": "Why it went wrong, in two or three plain sentences, from the evidence and code given. Say what is not certain."},
    "where": {"selector": {"text": {}}, "required": True,
              "description": "What to change: a file name from the code given, the script's entity id, a setting, or 'unknown'."},
    "fix": {"selector": {"text": {"multiline": True}}, "required": True,
            "description": "The change itself: the new code or YAML for the part that changes, or the steps. No commentary."},
    "test": {"selector": {"text": {"multiline": True}}, "required": True, "description": "How to check it worked, in one or two sentences."},
    "sure": {"selector": {"select": {"options": ["high", "medium", "low"]}}, "required": True,
             "description": "high only when the evidence shows the cause; low when it's a guess"},
}


def plain_question(asked: str) -> bool:
    """Something that can be asked again without any chance of it doing something."""
    return (bool(_QUESTION.search(asked.strip())) and not _COMMAND.search(asked) and len(asked.split()) >= 3
            and not sensitive_reading(asked))


def signature(kind: str, detail: str, tools: list[str]) -> tuple[str, str, str]:
    """What makes two problems the same fault: its kind, the tool, and the reason without names and numbers."""
    tool, _, reason = detail.partition(": ") if kind in ("tool_failed", "action_failed") else ("", "", "")
    reason = re.sub(r"\s*\(put right on a retry\)", "", reason)
    if not tool:
        tool = "+".join(sorted(tools)[:3])
    return kind, tool.strip(), " ".join(_VARIES.sub("…", reason).split())[:120].casefold()


def faults(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The recorded problems as faults, worst first: how often, and every turn it happened in."""
    found: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in records:
        for p in row.get("problems") or []:
            kind = p.get("kind")
            if kind not in WEIGHT:  # "put right" and "second look" were caught before they were said
                continue
            key = signature(kind, str(p.get("detail") or ""), row.get("tools") or [])
            fault = found.setdefault(key, {"id": hashlib.sha1("|".join(key).encode()).hexdigest()[:10], "kind": kind,
                                           "tool": key[1], "score": 0.0, "turns": []})
            if any(t["time"] == row["time"] for t in fault["turns"]):
                continue
            fault["score"] += WEIGHT[kind] * (0.5 if "put right on a retry" in str(p.get("detail")) else 1)
            fault["turns"].append({"time": row["time"], "asked": row.get("asked") or "", "said": row.get("said") or "",
                                   "tools": row.get("tools") or [], "detail": str(p.get("detail") or "")[:300]})
    return sorted((f for f in found.values() if f["score"] >= ENOUGH), key=lambda f: (-f["score"], f["turns"][0]["time"]))


def source_of(tool: str) -> tuple[str, str] | None:
    """(file name, source) of the class in Sentient's own code that is this voice tool. Reads files: use an executor."""
    for path in sorted(HERE.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if f'"{tool}"' not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.ClassDef) and any(
                    isinstance(part, ast.Assign) and getattr(part.targets[0], "id", "") == "name"
                    and isinstance(part.value, ast.Constant) and part.value.value == tool for part in node.body):
                return path.name, (ast.get_source_segment(text, node) or "")[:SOURCE_MAX]
    return None


def _checker(kind: str) -> tuple[str, str] | None:
    """The rule that judged it, for a fault no single tool is behind: the rule itself may be what's wrong."""
    text = (HERE / "reliability.py").read_text(encoding="utf-8")
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == "classify":
            return "reliability.py", (ast.get_source_segment(text, node) or "")[:SOURCE_MAX]
    return None


def check_fix(where: str, fix: str) -> str | None:
    """What's plainly wrong with a suggested change, or None."""
    name = Path(where.strip().strip("`")).name
    if name.endswith(".py"):
        if not (HERE / name).is_file():
            return f"there's no {name} in Sentient"
        code = re.sub(r"^```\w*\n|\n?```\s*$", "", fix.strip())
        body = textwrap.dedent(code)
        for attempt in (body, "class _:\n" + textwrap.indent(body, "    "), "async def _():\n" + textwrap.indent(body, "    ")):
            try:
                ast.parse(attempt)
                return None
            except SyntaxError:
                continue
        return "the suggested code isn't valid as it stands"
    return None


def as_text(item: dict[str, Any], lab: dict[str, Any] | None = None) -> str:
    """One write-up to copy: for a pull request, an issue or a coding assistant."""
    out = [f"# {item['title']}", "", f"Sentient {item['version']}. Seen {len(item['turns'])} time{'s' if len(item['turns']) != 1 else ''}."]
    if item.get("local_draft"):
        out += ["", "Local AI draft from the configured alternative. Check the evidence, code and suggested test yourself."]
    out += ["", "## What happened"]
    for t in item["turns"][:4]:
        out += [f"- {t['time'][:16].replace('T', ' ')} UTC. Asked: \"{t['asked']}\" Said: \"{t['said']}\"",
                f"  Tools: {', '.join(t['tools']) or 'none'}. Noted: {t['detail'] or 'nothing more'}"]
    if again := item.get("again"):
        out.append(f"- Asked again on {again['time'][:10]}: \"{again['said']}\" Still wrong: {again['why']}")
    out += ["", f"## Likely cause ({item['sure']} confidence)", item["cause"], "", f"## Suggested change: {item['where']}", item["fix"]]
    if item.get("caution"):
        out += ["", f"Check this first: {item['caution']}."]
    out += ["", "## How to test it", item["test"], "",
            "Suggested by AI from the evidence above. It hasn't been tried."]
    if lab is not None:
        from .repair_lab import text

        out += ["", text(lab)]
    return "\n".join(out)


class WriteUps:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt: Callable[[], Any]) -> None:
        self.hass, self.options, self._rt = hass, options, rt
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.writeups", private=True)
        self.items: list[dict[str, Any]] = []  # newest first
        self._generation = 0  # forget must invalidate in-flight results too
        self.settled: dict[str, dict[str, str]] = {}  # fault id -> {time, how, version}: answered now, or dismissed
        self.last_test: dict[str, Any] = {}  # bounded digest/grade evidence, never raw questions
        self.test_history: list[dict[str, Any]] = []  # latest completed test per observed version

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_WRITE_UPS, True))

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.items = [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("id")]
        self.settled = dict(data.get("settled") or {})
        self.last_test = dict(data.get("last_test") or {})
        from .learning_effectiveness import retain_selftests

        saved = data.get("test_history") or []
        self.test_history = retain_selftests([*(saved if isinstance(saved, list) else []), self.last_test],
                                             now=dt_util.utcnow())
        self.configure()

    def configure(self) -> None:
        if not self.enabled and (self.items or self.settled or self.last_test or self.test_history):
            self.clear()

    def clear(self) -> None:
        self._generation += 1
        self.items, self.settled, self.last_test, self.test_history = [], {}, {}, []
        self._save()

    def record_selftest(self, results: list[dict[str, Any]], when: str) -> None:
        """Receive original marks from the existing completed test, never run one."""
        if not self._allowed(self._rt()):
            return
        from .repair_lab import snapshot
        from .learning_effectiveness import retain_selftests

        self.last_test = snapshot(results, when, self._version())
        self.test_history = retain_selftests([*self.test_history, self.last_test], now=dt_util.utcnow())
        self._save()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"items": self.items, "settled": self.settled, "last_test": self.last_test,
                                              "test_history": self.test_history}, 2)

    def dismiss(self, item_id: str) -> bool:
        if not any(i["id"] == item_id for i in self.items):
            return False
        self._settle(item_id, "dismissed")
        return True

    def _settle(self, item_id: str, how: str) -> None:
        self.items = [i for i in self.items if i["id"] != item_id]
        self.settled[item_id] = {"time": dt_util.utcnow().isoformat(), "how": how, "version": self._version()}
        self._save()

    def _version(self) -> str:
        from .whatsnew import NOTES

        return next(iter(NOTES))

    # ----- once a night -------------------------------------------------------------------------
    def _allowed(self, rt: Any) -> bool:
        reliability = getattr(rt, "reliability", None)
        return bool(self.enabled and reliability is not None and reliability.enabled and not rt.speech.guest_mode
                    and self.options.get("background_thinker", True))

    async def async_look(self) -> str | None:
        """One fault: tried again, then written up. Returns its id when something was written."""
        rt = self._rt()
        reliability = getattr(rt, "reliability", None)
        if not self._allowed(rt):
            return None
        if getattr(reliability, "replay_enabled", False):
            # The local review path needs only a problem category. In this
            # mode neither the existing retry nor the write-up calls an agent.
            reliability.notice_cases(fault["kind"] for fault in faults(reliability.records))
            return None
        from .background_trial import local_fault_enabled, resources_ready

        stamp = self._stamp(rt)
        options = self.options
        if local_fault_enabled(options) and (
                rt.ai.capped or rt.ai._background_busy() or not resources_ready(self.hass, rt)):
            return None
        oldest = (dt_util.utcnow() - KEEP).isoformat()
        self.items = [i for i in self.items if i["made"] >= oldest]
        self.settled = {k: v for k, v in self.settled.items() if v["time"] >= oldest}
        for fault in faults(reliability.records):
            if not self._due(fault):
                continue
            again = await self._again(rt, fault)
            if not self._current(rt, options, stamp):
                return None
            if again is not None and again["why"] is None:
                self._settle(fault["id"], "answered")
                rt.timeline.add("mind", f"Tried again and answered it: {fault['turns'][0]['asked']}", "a question it got wrong before")
                return None
            return await self._write(rt, fault, again)
        return None

    def _due(self, fault: dict[str, Any]) -> bool:
        if (done := self.settled.get(fault["id"])) is not None:
            # it came back: only a problem since it was settled counts, and only on a version after a dismissal
            fault["turns"] = [t for t in fault["turns"] if t["time"] > done["time"]]
            return bool(fault["turns"]) and (done["how"] != "dismissed" or done["version"] != self._version())
        item = next((i for i in self.items if i["id"] == fault["id"]), None)
        if item is None:
            return True
        if len(fault["turns"]) > len(item["turns"]):  # more of the same: the evidence grows, without asking the AI again
            item["turns"] = fault["turns"][:10]
            self._save()
        return item["version"] != self._version() and fault["turns"][0]["time"] > item["made"]

    async def _again(self, rt: Any, fault: dict[str, Any]) -> dict[str, Any] | None:
        """Ask the newest question again, when it's one that can only be answered."""
        asked = next((t["asked"] for t in fault["turns"] if plain_question(t["asked"]) and not t["asked"].endswith("…")), None)
        if asked is None or getattr(rt, "selftest", None) is None:
            return None
        found = await rt.selftest.async_again(asked)
        if found is None:
            return None
        return {"time": dt_util.utcnow().isoformat(), "said": found["said"][:300], "why": found["why"]}

    def _stamp(self, rt):
        return (self._generation, rt.ai._generation, getattr(rt.speech, "_privacy_generation", 0),
                getattr(rt.speech, "_guest_generation", 0))

    def _current(self, rt, options, stamp):
        return (self.options is options and self._rt() is rt and self._allowed(rt)
                and stamp == self._stamp(rt))

    async def _write(self, rt: Any, fault: dict[str, Any], again: dict[str, Any] | None) -> str | None:
        from .ai import async_generate
        from .background_trial import evidence_check, local_fault_enabled, resources_ready
        from .reliability import KINDS

        owner = rt.ai
        options = self.options
        stamp = self._stamp(rt)

        def current():
            return self._current(rt, options, stamp)

        tool = fault["tool"].split("+")[0].split("__")[-1]
        source = await self.hass.async_add_executor_job(source_of, tool) if tool else None
        if not source:
            source = await self.hass.async_add_executor_job(_checker, fault["kind"])
        if not source or not current():
            return None
        # Never forward household YAML, tool arguments, error details or transcripts.
        evidence = {"question_retried": again is not None, "turns": [
            {"question": plain_question(t["asked"]), "tool_count": len(t["tools"]), "reply": bool(t["said"])}
            for t in fault["turns"][:5]]}
        data: dict[str, Any] = {
            "task_name": "Sentient: write up a fault", "structure": STRUCTURE,
            "instructions": (
                "You look after Sentient, a Home Assistant integration written in Python whose voice uses tools. A voice turn went "
                f"wrong in the same way {len(fault['turns'])} time(s): {KINDS[fault['kind']]}. Work out why from the evidence, and "
                "suggest the smallest change that would put it right. Use only the evidence and the code below: don't invent "
                "functions, files, settings or entity ids. The note itself can be wrong (the rule that judged the turn is "
                "code too); say so if that's what the evidence shows. Speech recognition mishears words. British English.\n\n"
                f"Evidence:\n{json.dumps(evidence, ensure_ascii=False, indent=1)}\n"
                "Transcripts and house scripts are withheld. State what cannot be established.\n"
                + f"\nCode, {source[0]}:\n{source[1]}"),
        }
        if entity := self.options.get(CONF_SMART_AI) or self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = entity
        local_draft = False
        answer = None
        async def validate(value):
            # A small model can invent plausible filenames and code. Only
            # accept the exact file it was shown, with a bounded, syntactically
            # valid suggestion. This is not evidence that the code works.
            return (value.get("where", "").strip() == source[0]
                    and all(isinstance(value.get(k), str) and 0 < len(value[k].strip()) <= limit
                            for k, limit in (("cause", 1500), ("fix", 6000), ("test", 800)))
                    and await self.hass.async_add_executor_job(check_fix, source[0], value["fix"]) is None)

        if local_fault_enabled(options):
            status, answer, attempted = await owner.background_trial.async_fault_draft(rt, data, current, validate)
            if status == "defer" or not current():
                return None
            local_draft = status == "local"
            if not local_draft:
                # An interruption, changing privacy or busy cameras must not
                # turn into an unexpected extra cloud call. An unavailable or
                # invalid local provider may use the original provider instead.
                if owner._background_busy() or not resources_ready(self.hass, rt):
                    return None
                if not attempted and not owner.spend("fault write-up"):
                    return None
        if not local_draft:
            try:
                # Existing providers keep their normal fallback policy, but
                # do not repeat a busy ordinary request after a local failure.
                with evidence_check("write up a fault", validate):
                    result = (await async_generate(self.hass, data, 90, retry_busy=False)
                              if local_fault_enabled(options) else await async_generate(self.hass, data, 90))
                answer = result.get("data") or {}
            except Exception as err:  # noqa: BLE001 - tried again another night
                _LOGGER.debug("Couldn't write up a fault: %s", err)
                return None
        if not current() or not isinstance(answer, dict) or not all(
                isinstance(answer.get(k), str) and answer[k].strip() for k in ("cause", "where", "fix", "test")):
            return None
        first = fault["turns"][0]
        sure = answer.get("sure") if answer.get("sure") in ("high", "medium", "low") else "low"
        caution = await self.hass.async_add_executor_job(check_fix, answer["where"], answer["fix"])
        if not current():
            return None
        item = {"id": fault["id"], "made": dt_util.utcnow().isoformat(), "version": self._version(), "kind": fault["kind"],
                "title": f"{KINDS[fault['kind']]}: \"{first['asked'][:80]}\"", "turns": fault["turns"][:10], "again": again,
                "cause": answer["cause"].strip()[:1500], "where": answer["where"].strip()[:200], "fix": answer["fix"].strip()[:6000],
                "test": answer["test"].strip()[:800], "sure": "low" if caution or local_draft else sure,
                "caution": caution, **({"local_draft": True} if local_draft else {})}
        from .repair_lab import baseline

        item["repair_baseline"] = baseline(rt, item)
        self.items = [item, *(i for i in self.items if i["id"] != item["id"])][:MOST]
        if local_draft:
            owner.note_routing_usage("fault_draft_accepted")
            owner.note_routing_usage("fault_draft", data.get("entity_id"), options.get("ai_routing_alternative"))
        self.settled.pop(item["id"], None)
        self._save()
        rt.timeline.add("mind", f"Wrote up something I keep getting wrong: {first['asked']}", "on the Mind page, with a suggested fix")
        return item["id"]

    def listing(self) -> list[dict[str, Any]]:
        from .repair_lab import report

        rt = self._rt()
        if rt is None or not self.enabled or rt.speech.guest_mode or not rt.reliability.enabled:
            return []
        output = []
        for item in self.items:
            lab = report(rt, item)
            output.append({**{k: item[k] for k in ("id", "made", "title", "cause", "where", "sure", "caution")},
                           "times": len(item["turns"]),
                           "title": f"Local AI draft: {item['title']}" if item.get("local_draft") else item["title"],
                           "text": as_text(item, lab), "repair_lab": lab,
                           **({"local_draft": True} if item.get("local_draft") else {})})
        return output
