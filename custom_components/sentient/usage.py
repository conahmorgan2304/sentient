"""How it's used: which optional features are earning their keep, from what Sentient already sees.

A feature counts as used when one of its voice tools is called, it says something (by the source it speaks
under), or it does its job without a word: a timeline entry that names the feature it's for (heating, auto-off). Kept per day for 35 days — names and counts only. The "How it's used" page lists what's on
and used this month, what's on but never used (worth switching off to keep things simple), and what's off.

1.78 feature health: the same counts, plus the AI gate's jobs of the last 7 days (each kind of job belongs to the
feature it works for), give every feature a badge on the Mind page: working, quiet (on, but nothing has used it for
"feature_quiet_days"), new (counting began too recently to say), a problem (its AI isn't answering, or its own AI
allowance is used up today) or off. The Mind sensor carries only the totals, for the dashboard's Features ring.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EVENT_SPOKE
from .timeline import EVENT_TIMELINE

KEEP_DAYS = 35
# feature id -> (name, the setting that switches it, settings page, tools, speech sources (prefixes))
FEATURES: dict[str, tuple[str, str | None, str, tuple[str, ...], tuple[str, ...]]] = {
    "briefings": ("Briefings", "briefings", "briefing", ("sentient_briefing",), ("briefing",)),
    "welcome": ("Welcome home", "welcome_home", "noticing", (), ("welcome",)),
    "visitors": ("Visitors at the door", "door_camera", "door", ("sentient_visitors",), ("visitors", "parcel")),
    "offers": ("Offers", None, "offers", ("sentient_accept_offer",), ("offer",)),
    "alarms": ("Alarms and announcements", None, "alarms", ("sentient_alarm",), ("alarm", "announce")),
    "routines": ("Learned routines", "suggest_routines", "noticing", ("sentient_routines", "sentient_adopt_routine"), ("learning",)),
    "noticing": ("Remarks about what changed", None, "noticing", (), ("notice",)),
    "curiosity": ("Curious questions", "curiosity", "mind", (), ("curious",)),
    "foresight": ("A look at tomorrow", "foresight", "mind", (), ("thought",)),
    "watches": ("Watches and reminders", None, "mind", ("sentient_watch", "sentient_remind"), ("watch", "reminder")),
    "cameras": ("Looking through cameras", None, "spots", ("sentient_look", "sentient_spot", "sentient_what_happened"), ()),
    "tidy": ("Tidy checks", "tidy_checks", "tidiness", ("sentient_tidy",), ("tidy",)),
    "books": ("Books and stories", "books", "reading", ("sentient_book",), ()),
    "games": ("Story games", "games", "games", ("sentient_game", "sentient_game_set", "sentient_game_log"), ()),
    "recipes": ("Recipes", "recipes", "reading", ("sentient_recipe",), ()),
    "lists": ("Lists by voice", "voice_lists", "skills", ("sentient_lists",), ()),
    "tonight": ("Ready for tonight", "ready_tonight", "safety", ("sentient_ready_tonight",), ("ready for tonight",)),
    "window_heating": ("Open-window heating", "window_heating", "heating", (), ("window heating",)),
    "manuals": ("Manuals", "manuals", "reading", ("sentient_manual",), ()),
    "house_model": ("House model", "house_model", "memory", ("sentient_what_if",), ()),
    "life": ("Life at home over the years", "life_memory", "mind", ("sentient_look_back",), ()),
    "goal_plans": ("Goals it works at itself", "goal_plans", "mind", ("sentient_house_goal",), ("goals",)),
    "goals": ("Goals", "goals", "mind", ("sentient_goal",), ()),
    "music": ("Music by asking", "music", "voice", ("sentient_music",), ()),
    "search": ("Web search", "web_search", "search", ("sentient_search",), ()),
    "party": ("Light shows", None, "party", ("sentient_party",), ()),
    "heating": ("Heating", "preheat", "heating", ("sentient_heating",), ()),
    "holiday": ("Holiday mode", "holiday_mode", "away", ("sentient_holiday",), ()),
    "maintenance": ("Maintenance", None, "maintenance", ("sentient_maintenance",), ("maintenance",)),
    "appliances": ("Appliances finishing", "appliance_announce", "appliances", (), ("appliance",)),
    "bins": ("Bins check", "bins_check", "bins", (), ("bins",)),
    "rain": ("Rain warnings", "rain_warnings", "rain", (), ("rain",)),
    "air": ("Air coach", "air_coach", "air", (), ("air",)),
    "animals": ("Animals", "hutch_check", "animals", (), ("animals",)),
    "autooff": ("Auto-off", None, "autooff", (), ("autooff",)),
    "cheap_power": ("Cheap-electricity nudges", None, "energy", (), ("cheap electricity",)),
    "rules": ("Rules", "rules", "mind", ("sentient_make_rule",), ("rule",)),
    "energy": ("Energy", "energy_insight", "energy", ("sentient_energy",), ()),
    "meters": ("Water, gas and heat", "utility_insight", "energy", ("sentient_meters",), ()),
}

# the AI gate's kinds of job (ai.py spend()) -> the feature they work for; the rest are Sentient's own upkeep
AI_FEATURE = {
    "briefing": "briefings", "welcome": "welcome", "doorbell": "visitors", "watches": "watches",
    "question": "cameras", "camera checks": "cameras", "clip watch": "cameras", "clips": "cameras",
    "tidy checks": "tidy", "book recap": "books", "recipe": "recipes", "manual": "manuals", "tomorrow": "foresight",
    "animals": "animals", "bins": "bins", "noticing": "noticing",
}
CONF_FEATURE_HEALTH = "feature_health"
CONF_QUIET_DAYS = "feature_quiet_days"
QUIET_DAYS = 7


class Usage:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Any) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.usage")
        self.days: dict[str, dict[str, int]] = {}  # day -> feature -> count
        self.last: dict[str, str] = {}  # feature -> last day used
        self._by_tool = {t: f for f, spec in FEATURES.items() for t in spec[3]}
        self._unsubs: list = []

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.days, self.last = dict(data.get("days") or {}), dict(data.get("last") or {})
        listen = self.hass.bus.async_listen
        self._unsubs = [listen(EVENT_SPOKE, self._spoke), listen(EVENT_TIMELINE, self._did)]

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"days": self.days, "last": self.last}, 30)

    @callback
    def hit(self, feature: str) -> None:
        today = dt_util.now().date().isoformat()
        day = self.days.setdefault(today, {})
        day[feature] = day.get(feature, 0) + 1
        self.last[feature] = today
        if len(self.days) > KEEP_DAYS:
            for old in sorted(self.days)[:-KEEP_DAYS]:
                self.days.pop(old, None)
        self._save()

    @callback
    def tool(self, name: str) -> None:
        if (feature := self._by_tool.get(name)) is not None:
            self.hit(feature)

    @callback
    def _spoke(self, event: Event) -> None:
        source = str(event.data.get("source") or "")
        for feature, spec in FEATURES.items():
            if spec[4] and source.startswith(spec[4]):
                self.hit(feature)
                return

    @callback
    def _did(self, event: Event) -> None:
        if (feature := event.data.get("feature")) in FEATURES:
            self.hit(feature)

    def _on(self, feature: str) -> bool | None:
        key = FEATURES[feature][1]
        rt = self._rt()
        if feature in ("offers", "alarms", "autooff", "maintenance", "rules") and rt is not None:
            store = rt.lists.get({"alarms": "alarms", "rules": "rules"}.get(feature, feature))
            if store is not None and store.items and not store.enabled():  # has items, every one switched off
                return False
        if key is None:
            return True if feature not in ("cheap_power",) else bool(self.options.get("price_entity"))
        return bool(self.options.get(key))

    def _model_activity(self, feature):
        """One existing successful local learning receipt, not an inferred run count."""
        if feature != "house_model" or not self.options.get("house_model"):
            return None
        model = getattr(self._rt(), "house_model", None)
        if model is None or model.problem or not model.has_learned_evidence():
            return None
        at = dt_util.parse_datetime(model.learned_at or "")
        if at is not None and at.tzinfo is not None and at <= dt_util.utcnow():
            return dt_util.as_local(at).date().isoformat()
        return None

    def _usage_since(self, feature, cutoff, observed=None):
        used = sum(n.get(feature, 0) for d, n in self.days.items() if d >= cutoff)
        # When upgrading, an extant learning receipt proves at least one run
        # even if the old usage tracker never counted it. Never count twice.
        if observed and observed >= cutoff and not self.days.get(observed, {}).get(feature):
            used += 1
        return used

    def _last_activity(self, feature, observed=None):
        return max(self.last.get(feature) or "", observed or "") or None

    def report(self) -> dict[str, Any]:
        month = (dt_util.now() - timedelta(days=30)).date().isoformat()
        rows = []
        for feature, (name, key, page, _tools, _sources) in FEATURES.items():
            observed = self._model_activity(feature)
            used = self._usage_since(feature, month, observed)
            on = self._on(feature)
            rows.append({"id": feature, "name": name, "on": on, "page": page, "used_this_month": used,
                         "last_used": self._last_activity(feature, observed), "setting": key})
        return {
            "used": [r for r in rows if r["on"] and r["used_this_month"]],
            "never": [r for r in rows if r["on"] and not r["used_this_month"]],
            "off": [r for r in rows if not r["on"]],
            "since": min(self.days) if self.days else None,
        }

    def health(self, gate: Any = None) -> dict[str, Any]:
        """Each feature's badge for the Mind page, with its use and AI jobs over the last 7 days."""
        try:
            quiet = max(1, int(float(self.options.get(CONF_QUIET_DAYS, QUIET_DAYS))))
        except (TypeError, ValueError):
            quiet = QUIET_DAYS
        today = dt_util.now().date()
        week = (today - timedelta(days=6)).isoformat()
        cutoff = (today - timedelta(days=quiet - 1)).isoformat()
        since = min(self.days) if self.days else None
        too_new = since is None or since > cutoff
        ai_week = gate.week_by_purpose() if gate is not None else {}
        failing = bool(gate is not None and gate.failing)
        over = set()
        if gate is not None:
            from .ai import BUDGETS

            spent = {k for k, v in gate.budgets().items() if v["used"] >= v["cap"]}
            over = {AI_FEATURE[p] for p, key in BUDGETS.items() if key.removeprefix("budget_") in spent and p in AI_FEATURE}
        by_feature: dict[str, int] = {}
        other: dict[str, int] = {}
        for purpose, n in ai_week.items():
            if purpose in AI_FEATURE:
                by_feature[AI_FEATURE[purpose]] = by_feature.get(AI_FEATURE[purpose], 0) + n
            elif n:
                other[purpose] = n
        rows = []
        for feature, (name, key, page, _tools, _sources) in FEATURES.items():
            on = self._on(feature)
            observed = self._model_activity(feature)
            used = self._usage_since(feature, week, observed)
            ai = by_feature.get(feature, 0)
            last = self._last_activity(feature, observed)
            if not on:
                status, why = "off", ""
            elif failing and ai:
                status, why = "problem", "its AI isn't answering"
            elif feature in over:
                status, why = "problem", "its AI allowance is used up for today"
            elif (last and last >= cutoff) or ai:
                status, why = "working", ""
            elif too_new:
                status, why = "new", "not used yet"
            else:
                status, why = "quiet", f"nothing has used it for {quiet} days"
            rows.append({"id": feature, "name": name, "page": page, "setting": key, "on": bool(on), "status": status,
                         "why": why, "used_week": used, "ai_week": ai, "last_used": last})
        order = {"problem": 0, "quiet": 1, "working": 2, "new": 3, "off": 4}
        rows.sort(key=lambda r: (order[r["status"]], -r["used_week"] - r["ai_week"], r["name"]))
        return {"features": rows, "other_ai": dict(sorted(other.items(), key=lambda kv: -kv[1])),
                "quiet_days": quiet, "since": since, "totals": totals(rows)}


def totals(rows: list[dict[str, Any]]) -> dict[str, int]:
    """The few numbers the Mind sensor carries for the dashboard."""
    count = lambda status: sum(1 for r in rows if r["status"] == status)  # noqa: E731
    return {"on": sum(1 for r in rows if r["on"]), "working": count("working"), "quiet": count("quiet"),
            "new": count("new"), "problem": count("problem")}
