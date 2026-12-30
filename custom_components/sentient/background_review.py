"""Explicit, transient administrator review of one real background comparison.

Only verdict counts are persisted. A review is not automatic factual validation
and grants no authority to use a candidate result in production.
"""
from collections import deque
from copy import deepcopy
import json
from secrets import token_hex

from homeassistant.util import dt as dt_util

TTL = 3600
KEEP = 30
KEEP_SECONDS = 14 * 86400
# Diagnostic aggregate evidence, not raw content or routing authority.
# Twenty once-daily jobs cannot fit in two weeks, and weekly maintenance
# needs at least twenty weeks. Quality-routing holds still use 14 days.
READINESS_WINDOW_DAYS = {"tidy memory": 180, "related words for memories": 35, "briefing": 35,
                         "daily digest": 35, "overnight reflection": 35, "tomorrow": 35}


def evidence_window(kind):
    return READINESS_WINDOW_DAYS.get(kind, 14) * 86400

MAX_CONTENT = 18000
VERDICTS = {"accept", "reject", "unsure"}


class BackgroundReview:
    def __init__(self, hass):
        self.hass = hass
        self.pending = None
        self.timer = None
        self.rows = {}

    def clear_pending(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        self.pending = None

    def clear(self):
        self.clear_pending()
        self.rows.clear()

    def _expire(self):
        self.clear_pending()

    def _renew(self):
        if self.timer is not None:
            self.timer.cancel()
        self.pending["expires_at"] = dt_util.utcnow().timestamp() + TTL
        self.timer = self.hass.loop.call_later(TTL, self._expire)

    def _check_expiry(self):
        if self.pending and self.pending["expires_at"] <= dt_util.utcnow().timestamp():
            self.clear_pending()

    def arm(self, user):
        self._check_expiry()
        if self.pending:
            return False
        self.pending = {"user": user, "token": token_hex(16), "state": "armed"}
        self._renew()
        return True

    def claim(self):
        self._check_expiry()
        if self.pending and self.pending["state"] == "armed":
            self.pending["state"] = "running"
            return self.pending["token"]
        return None

    def finish(self, token, kind, prompt, reference, candidate, valid, agrees):
        self._check_expiry()
        if not self.pending or self.pending["token"] != token:
            return
        if not valid or len(json.dumps([prompt, reference, candidate], ensure_ascii=False)) > MAX_CONTENT:
            self.clear_pending()
            return
        self.pending.update(state="ready", job=kind, prompt=prompt, reference=deepcopy(reference),
                            candidate=deepcopy(candidate), decision_agreed=agrees)
        self._renew()

    def abandon(self, token):
        if self.pending and self.pending["token"] == token:
            self.clear_pending()

    def report(self, user):
        self._check_expiry()
        now = dt_util.utcnow().timestamp()
        jobs = []
        for kind, rows in sorted(self.rows.items()):
            rows = [row for row in rows if 0 <= now - row[0] <= evidence_window(kind)]
            if rows:
                jobs.append({"job": kind, "reviewed": len(rows),
                             **{v: sum(row[1] == v for row in rows) for v in sorted(VERDICTS)}})
        if self.pending and self.pending["user"] == user:
            return {"jobs": jobs, "pending": {k: deepcopy(v) for k, v in self.pending.items() if k != "user"}}
        return {"jobs": jobs, "pending": {"state": "busy"} if self.pending else None}

    def act(self, user, action, token=None):
        self._check_expiry()
        if action == "arm":
            return self.arm(user)
        if not self.pending or self.pending["user"] != user or self.pending["token"] != token:
            return False
        if action == "cancel":
            self.clear_pending()
            return True
        if action not in VERDICTS or self.pending["state"] != "ready":
            return False
        now = dt_util.utcnow().timestamp()
        kind = self.pending["job"]
        self.rows[kind] = deque((row for row in self.rows.get(kind, ()) if 0 <= now - row[0] <= evidence_window(kind)),
                                maxlen=KEEP)
        self.rows[kind].append((now, action))
        self.clear_pending()
        return True

    def saved(self):
        now = dt_util.utcnow().timestamp()
        return {kind: [row for row in rows if 0 <= now - row[0] <= evidence_window(kind)]
                for kind, rows in self.rows.items()}

    def restore(self, data, kinds):
        now = dt_util.utcnow().timestamp()
        if not isinstance(data, dict):
            return
        for kind, rows in data.items():
            if kind not in kinds or not isinstance(rows, list):
                continue
            valid = [tuple(row) for row in rows[-KEEP:] if isinstance(row, (list, tuple)) and len(row) == 2
                     and type(row[0]) in (int, float) and 0 <= now - row[0] <= evidence_window(kind)
                     and isinstance(row[1], str) and row[1] in VERDICTS]
            if valid:
                self.rows[kind] = deque(valid, maxlen=KEEP)
