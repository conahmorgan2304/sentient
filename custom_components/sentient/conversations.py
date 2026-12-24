"""Conversations: what was asked and said, across every speaker.

Home Assistant keeps each conversation's chat log only while it's going on. Sentient listens
to those logs for conversations that use the Sentient API (so its own background AI jobs never
count), and keeps a short record of each one — when, which room, what was asked and what was
said back. That lets any voice pick up where another left off ("what was I asking earlier?"),
and gives the overnight reflection something to think about. Kept for two weeks.
"""

from __future__ import annotations

from datetime import timedelta
import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_CONVERSATIONS, DOMAIN

_LOGGER = logging.getLogger(__name__)

KEEP_DAYS = 14
KEEP_MAX = 300
IDLE = timedelta(minutes=3)  # a conversation with nothing new for this long is finished
_WORD = re.compile(r"[a-z0-9']+")


def _short(text: str, limit: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"



# Sentient tools that change something (the rest only read)
SENTIENT_ACTIONS = {
    "sentient_remember", "sentient_forget", "sentient_correction", "sentient_announce", "sentient_watch",
    "sentient_remind", "sentient_cancel_watch", "sentient_dismiss_reminders", "sentient_adopt_routine", "sentient_forget_routine",
    "sentient_accept_offer", "sentient_alarm", "sentient_party", "sentient_quiet", "sentient_shush",
    "sentient_run_routine", "sentient_scene", "sentient_follow_up", "sentient_motion_lights", "sentient_spot",
}
CUT_OFF = re.compile(r"Error: [a-z]+(?:[_-][a-z]+)+")  # "Error: satellite_abort"
ACTION_WORDS = {
    "HassTurnOn": "Turned on", "HassTurnOff": "Turned off", "HassLightSet": "Set", "HassToggle": "Toggled",
    "HassClimateSetTemperature": "Set the temperature of", "HassSetPosition": "Moved", "HassVacuumStart": "Started",
    "HassVacuumReturnToBase": "Sent home", "HassMediaPause": "Paused", "HassMediaUnpause": "Resumed",
    "HassSetVolume": "Set the volume of", "HassMediaNext": "Skipped on",
}

SELFTEST_QUESTIONS = frozenset({
    "what's the temperature outside right now?", "is anything open?", "what reminders have i got?",
    "is the alarm on?", "what time is it?",
})


def drop_selftest_bursts(episodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove the self-test's questions from history: three or more of its questions within a minute."""
    def first(ep: dict[str, Any]) -> str:
        return next((t["text"] for t in ep.get("turns", []) if t.get("who") == "them"), "").strip().lower()

    def is_test(text: str) -> bool:
        # Match only the original questions and the exact new suffix, not a person\'s longer question.
        return text in SELFTEST_QUESTIONS or any(
            text == f"{question} please answer in english." for question in SELFTEST_QUESTIONS
        )

    marked = sorted((e for e in episodes if is_test(first(e))), key=lambda e: e["start"])
    doomed: set[int] = set()
    group: list[dict[str, Any]] = []

    def close() -> None:
        if len({first(e) for e in group}) >= 3:
            doomed.update(id(e) for e in group)

    for ep in marked:
        if group and (dt_util.parse_datetime(ep["start"]) - dt_util.parse_datetime(group[-1]["start"])).total_seconds() > 60:
            close()
            group = []
        group.append(ep)
    close()
    return [e for e in episodes if id(e) not in doomed]


class Conversations:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any]) -> None:
        self.hass = hass
        self._again: set[str] = set()  # conversations where the next "request" is Sentient asking its AI to look again
        self.skip: set[str] = set()  # conversations that aren't people talking (the self-test)
        # the question the self-test is asking right now: its conversation is marked as soon as the question
        # arrives (HA gives it a new id, so it can't be named beforehand), and the tools' results are kept for it
        self.testing: str | None = None
        self.test_tools: dict[str, list[dict[str, Any]]] = {}
        self.options = options
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.conversations")
        self.episodes: list[dict[str, Any]] = []  # newest first
        self._open: dict[str, dict[str, Any]] = {}  # conversation id -> episode being written
        self._ours: dict[str, dict[str, Any]] = {}  # conversation id -> room/device, for ones using Sentient
        self._unsubs: list = []
        self.timeline: Any = None  # set by the runtime: where voice actions are logged
        self.guard: Any = None  # set by the runtime: puts back what a voice switched by mistake
        self.reliability: Any = None  # set by the runtime: checks each voice turn for mistakes
        self._kept_out: set[str] = set()  # conversations one person's own things came up in: never in the shared record

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.episodes = data.get("episodes", [])
        if (kept := drop_selftest_bursts(self.episodes)) != self.episodes:
            self.episodes = kept  # older versions kept the nightly self-test as if people had asked
            self._save()
        try:
            from homeassistant.components.conversation.chat_log import async_subscribe_chat_logs
        except ImportError:  # older Home Assistant: nothing to listen to
            _LOGGER.debug("Chat log subscriptions not available")
            return
        self._unsubs.append(async_subscribe_chat_logs(self.hass, self._chat))
        self._unsubs.append(async_track_time_interval(self.hass, self._tidy, timedelta(minutes=1)))

    @callback
    def async_stop(self) -> None:
        for cid in list(self._open):
            self._finish(cid)
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"episodes": self.episodes}, 10)

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_CONVERSATIONS, True))

    # ----- listening -------------------------------------------------------------------
    @callback
    def attach(self, conversation_id: str, device_id: str | None, platform: str | None = None) -> None:
        """Called when a conversation asks for the Sentient API: this one's worth keeping."""
        from .selftest import ACTIVE

        if ACTIVE.get() or conversation_id in self.skip:
            return  # the house testing itself: not a conversation worth remembering
        if conversation_id not in self._ours:
            self._ours[conversation_id] = {"room": self._room(device_id), "device_id": device_id, "via": platform}
            if (ep := self._open.get(conversation_id)) is not None:
                ep.update(room=self._ours[conversation_id]["room"], via=platform)

    @callback
    def keep_out(self, conversation_id: str) -> None:
        """Somebody's personal things came up (members.py): leave this conversation out of what every voice can read."""
        self._kept_out.add(conversation_id)
        self._open.pop(conversation_id, None)
        if self.reliability is not None:
            self.reliability.forget(conversation_id)

    def _room(self, device_id: str | None) -> str | None:
        if not device_id or (device := dr.async_get(self.hass).async_get(device_id)) is None:
            return None
        area = ar.async_get(self.hass).async_get_area(device.area_id) if device.area_id else None
        return area.name if area else device.name_by_user or device.name

    @callback
    def _chat(self, conversation_id: str, event_type: Any, data: dict[str, Any]) -> None:
        kind = str(event_type)
        if kind.endswith("created") and (first := (data.get("chat_log") or {}).get("content")):
            # Home Assistant 2026.12 puts a new conversation's first message in "created" and sends no "content_added"
            # for it. Live 23 Dec: only follow-ups were logged, 3 turns in a week of 196 speaker runs. Older versions
            # send "created" before the message is in it, so it's never counted twice.
            for item in first:
                if isinstance(item, dict) and item.get("role") == "user":
                    self._chat(conversation_id, "content_added", {"content": item})
        content = (data.get("content") or {}) if kind.endswith("content_added") else {}
        # 16 Nov: the self-test puts its own id in skip before asking, so "not in skip" never matched and every
        # answer was scored with no tools seen (a failed camera look-up could pass)
        from .selftest import ACTIVE

        if ACTIVE.get() and self.testing is not None and conversation_id not in self.test_tools:
            self.skip.add(conversation_id)  # the self-test: not counted as a person talking, nor in reliability
            self.test_tools[conversation_id] = []
            if self.reliability is not None:
                self.reliability.forget(conversation_id)
        if conversation_id in self.skip:
            if kind.endswith("deleted"):
                self.skip.discard(conversation_id)
            if content.get("role") == "tool_result" and (kept := self.test_tools.get(conversation_id)) is not None:
                kept.append(content)
            return
        if kind.endswith("deleted"):
            self._kept_out.discard(conversation_id)
            self._finish(conversation_id)
            if self.reliability is not None:
                self.reliability.forget(conversation_id)
            return
        when = dt_util.utcnow()
        if content.get("role") == "user" and conversation_id in self._again:
            self._again.discard(conversation_id)
            return  # Sentient asking its AI to look again (self_check.py): not something a person said
        if conversation_id in self._kept_out:
            if content.get("role") == "tool_result":
                self._tool_result(content, conversation_id)
            return
        if content.get("role") == "assistant" and CUT_OFF.fullmatch(str(content.get("content") or "")):
            if self.reliability is not None:
                self.reliability.forget(conversation_id)
            return  # Home Assistant's own note that the reply was cut off, not something that was said
        if kind.endswith("content_added") and self.reliability is not None:
            self._check(conversation_id, content, when)
        if not kind.endswith("content_added") or not self.enabled:
            return
        content = data.get("content") or {}
        if content.get("role") == "tool_result":
            self._tool_result(content, conversation_id)
            return
        role, text = content.get("role"), content.get("content")
        if role not in ("user", "assistant") or not text or not isinstance(text, str):
            return
        at = when.isoformat()
        ep = self._open.get(conversation_id)
        if ep is None:
            ours = self._ours.get(conversation_id) or {}
            ep = self._open[conversation_id] = {
                "id": conversation_id[-10:], "start": dt_util.utcnow().isoformat(), "room": ours.get("room"),
                "via": ours.get("via"), "turns": [],
            }
        ep["turns"].append({"who": "them" if role == "user" else "me", "text": _short(text, 400),
                            "at": at})
        ep["last"] = at
        del ep["turns"][:-12]

    @callback
    def relay(self, inner: str, outer: str, content: dict[str, Any]) -> None:
        """A tool used in one conversation for a reply that's recorded in another (carrying on an earlier one).

        20 Dec, live: "Volume 3" really changed the speaker, but was noted as "said it was done, but nothing was done"
        because the tool ran in the conversation being carried on and the reply was recorded in the new one."""
        if self.reliability is not None and outer in self._ours:
            self.reliability.relay(inner, outer, content)

    @callback
    def try_again(self, conversation_id: str) -> None:
        """The reply just written won't be said: the AI is about to have one more go at the same request."""
        self._again.add(conversation_id)
        if self.reliability is not None:
            self.reliability.try_again(conversation_id)

    @callback
    def tried_again(self, conversation_id: str, unsaid: str) -> None:
        """Keep only the reply that will be said. When the second go gave nothing, the first one still stands."""
        self._again.discard(conversation_id)
        turns = (self._open.get(conversation_id) or {}).get("turns", [])
        said = [turn for turn in turns if turn["who"] == "me"]
        if len(said) > 1 and turns[-1]["who"] == "me" and said[-2]["text"] == _short(unsaid, 400):
            turns.remove(said[-2])
        if self.reliability is not None:
            self.reliability.tried_again(conversation_id, unsaid)

    @callback
    def _check(self, conversation_id: str, content: dict[str, Any], when) -> None:
        """Hand each voice turn to the reliability check: the question, the tools' results, the answer."""
        role, text = content.get("role"), content.get("content")
        if role == "user" and isinstance(text, str) and text:
            self.reliability.asked(conversation_id, text)
        elif role == "tool_result":
            self.reliability.tool(conversation_id, content)
        elif role == "assistant" and isinstance(text, str) and text and not content.get("tool_calls"):
            if conversation_id in self._ours:  # a conversation using Sentient, not a background AI job
                source = self._ours.get(conversation_id) or {}
                self.reliability.answered(conversation_id, text, source.get("room"), source.get("device_id"), when=when)
            else:
                self.reliability.forget(conversation_id)

    @callback
    def _tool_result(self, content: dict[str, Any], conversation_id: str | None = None) -> None:
        """What a voice actually did: put each device action on the timeline, with what didn't work."""
        if self.timeline is None:
            return
        name = str(content.get("tool_name") or "").split("__")[-1]  # "assist__intent__HassTurnOff" -> "HassTurnOff"
        result = content.get("tool_result") or {}
        if name.startswith("sentient_"):
            if name not in SENTIENT_ACTIONS:
                return
            err = result.get("error") if isinstance(result, dict) else None
            args = content.get("tool_args") or {}
            from .members import active

            if name in ("sentient_remember", "sentient_forget") and active(self.hass) is not None:
                args = {}  # the log is everybody's: what one person had remembered or forgotten isn't written in it
            what = next((str(v) for v in args.values() if isinstance(v, str)), "") if isinstance(args, dict) else ""
            self.timeline.add("voice", f"{name.removeprefix('sentient_').replace('_', ' ').capitalize()}"
                              + (f": {_short(what, 80)}" if what else ""), f"by voice{'; failed: ' + str(err) if err else ''}")
            return
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, dict) or not ("success" in data or "failed" in data):
            return  # a question, not an action
        def names(items: Any) -> list[str]:
            return [str(t.get("name")) for t in items or [] if isinstance(t, dict) and t.get("name")]
        ok, bad = names(data.get("success")), names(data.get("failed"))
        if not ok and not bad:
            return
        verb = ACTION_WORDS.get(name) or re.sub(r"(?<!^)(?=[A-Z])", " ", name.removeprefix("Hass")).capitalize()
        detail = "by voice" + (f"; didn't work: {', '.join(bad)}" if bad else "")
        self.timeline.add("voice", f"{verb} {', '.join((ok or bad)[:4])}" + (f" and {len(ok) - 4} more" if len(ok) > 4 else ""), detail)
        if self.guard is not None and name in ("HassTurnOn", "HassTurnOff", "HassToggle"):
            ours = self._ours.get(conversation_id or "") or {}
            self.guard.note([conversation_id or "", ours.get("device_id") or ""], data.get("success") or [])
            ep = self._open.get(conversation_id or "") or {}
            said = next((t["text"] for t in reversed(ep.get("turns", [])) if t["who"] == "them"), "")
            if said:
                self.hass.async_create_task(self._async_guard(said, data.get("success") or []), eager_start=False)

    async def _async_guard(self, said: str, targets: list) -> None:
        restored = await self.guard.async_put_back(said, targets)
        if restored and self.timeline is not None:
            self.timeline.add("voice", f"Put back {', '.join(restored[:4])}" + (f" and {len(restored) - 4} more" if len(restored) > 4 else ""),
                              f"the voice switched more than was asked for (\"{_short(said, 60)}\")")

    @callback
    def _tidy(self, _now=None) -> None:
        cutoff = (dt_util.utcnow() - IDLE).isoformat()
        for cid, ep in list(self._open.items()):
            if ep.get("last", ep["start"]) < cutoff:
                self._finish(cid)
        oldest = (dt_util.utcnow() - timedelta(days=KEEP_DAYS)).isoformat()
        before = len(self.episodes)
        self.episodes = [e for e in self.episodes if e["start"] >= oldest][:KEEP_MAX]
        if len(self.episodes) != before:
            self._save()

    @callback
    def amend_said(self, conversation_id: str, sentences: list[str], *, replacement: str | None = None) -> None:
        """Take sentences out of what was last said in a conversation (a security offer that was never spoken)."""
        for ep in [self._open.get(conversation_id)] + [e for e in self.episodes if e.get("id") == conversation_id[-10:]]:
            if not ep:
                continue
            for turn in reversed(ep.get("turns", [])):
                if turn.get("who") == "me":
                    text = turn["text"]
                    for sentence in sentences:
                        text = text.replace(sentence, "", 1)
                    turn["text"] = _short(replacement, 400) if replacement is not None else " ".join(text.split())
                    break

    @callback
    def drop(self, conversation_id: str) -> None:
        """Forget a conversation that wasn't a person talking, and ignore the rest of it.

        Home Assistant swaps an unknown conversation id for one of its own, so the self-test can't
        name its conversation beforehand; it calls this with the id it was given back.
        """
        self.skip.add(conversation_id)
        self._open.pop(conversation_id, None)
        self._ours.pop(conversation_id, None)
        short = conversation_id[-10:]
        if any(e.get("id") == short for e in self.episodes):
            self.episodes = [e for e in self.episodes if e.get("id") != short]
            self._save()

    @callback
    def _finish(self, conversation_id: str) -> None:
        ep = self._open.pop(conversation_id, None)
        ours = self._ours.pop(conversation_id, None)
        if ep is None or ours is None:
            return  # not a conversation that used Sentient (a background AI job, say)
        if not any(t["who"] == "them" for t in ep["turns"]):
            return  # only Sentient talking (an announcement-style question nobody answered)
        ep.pop("last", None)
        self.episodes.insert(0, ep)
        del self.episodes[KEEP_MAX:]
        self._save()

    # ----- reading -----------------------------------------------------------------------
    def recent(self, hours: float = 24, limit: int = 50, exclude: str | None = None) -> list[dict[str, Any]]:
        """Finished and ongoing conversations, newest first."""
        cutoff = (dt_util.utcnow() - timedelta(hours=hours)).isoformat()
        open_eps = [
            {**ep, "ongoing": True} for cid, ep in self._open.items()
            if cid in self._ours and cid != exclude and any(t["who"] == "them" for t in ep["turns"])
        ]
        out = sorted(open_eps, key=lambda e: e["start"], reverse=True) + self.episodes
        return [e for e in out if e["start"] >= cutoff][:limit]

    def answered_already(self, conversation_id: str | None) -> bool:
        """Whether this conversation already has an answer in it (so a follow-up belongs to that)."""
        return any(t["who"] == "me" for t in (self._open.get(conversation_id or "") or {}).get("turns", ()))

    def search(self, query: str | None, days: float = 7, limit: int = 8) -> list[dict[str, Any]]:
        eps = self.recent(hours=days * 24, limit=KEEP_MAX)
        words = {w for w in _WORD.findall((query or "").lower()) if len(w) > 2}
        if words:
            scored = []
            for ep in eps:
                hay = " ".join(t["text"] for t in ep["turns"]).lower()
                score = sum(1 for w in words if w in hay)
                if score:
                    scored.append((score, ep))
            scored.sort(key=lambda s: (s[0], s[1]["start"]), reverse=True)
            eps = [e for _, e in scored]
        return [self.describe(e) for e in eps[:limit]]

    def describe(self, ep: dict[str, Any]) -> dict[str, Any]:
        when = dt_util.as_local(dt_util.parse_datetime(ep["start"]))
        return {
            "when": f"{when:%a %H:%M}", "room": ep.get("room"),
            "conversation": [f"{'They' if t['who'] == 'them' else 'You'}: {_short(t['text'], 220)}" for t in ep["turns"]],
        }

    def prompt_lines(self, exclude: str | None = None, hours: float = 12, limit: int = 4, *, query: str = "") -> list[str]:
        from .memory import relevant_text

        out = []
        for ep in self.recent(hours=hours, limit=20 if query else limit, exclude=exclude):
            when = dt_util.as_local(dt_util.parse_datetime(ep["start"]))
            asked = next((t["text"] for t in ep["turns"] if t["who"] == "them"), "")
            if query and not relevant_text(query, asked):
                continue
            said = next((t["text"] for t in reversed(ep["turns"]) if t["who"] == "me"), "") if not query else ""
            room = f", {ep['room']}" if ep.get("room") else ""
            line = f"- {when:%H:%M}{room}: asked \"{_short(asked, 110)}\""
            if said:
                line += f" — you said \"{_short(said, 110)}\""
            out.append(line)
            if len(out) >= limit:
                break
        return out

    def count_today(self) -> int:
        start = dt_util.start_of_local_day().isoformat()
        return sum(1 for e in self.recent(hours=24, limit=KEEP_MAX) if e["start"] >= start)
