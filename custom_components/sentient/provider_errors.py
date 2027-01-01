"""Provider error text shared by voice and background retry policy."""

import re

_HARD_QUOTA = re.compile(
    r"\b(?:daily|monthly|per.day|per.month)\b[^.\n]{0,80}\b(?:quota|limit)\b"
    r"|\b(?:quota|limit)\b[^.\n]{0,80}\b(?:daily|monthly|per.day|per.month)\b"
    r"|\b(?:quota|limit)\b[^.\n]{0,80}(?:check your plan|billing details|insufficient_quota)"
    r"|\binsufficient_quota\b|\b(?:billing|credit) (?:limit|quota) (?:exceeded|exhausted)\b"
    r"|\b(?:monthly|daily|project) (?:spending|spend|budget|billing) cap\b"
    r"|\b(?:spending|spend|budget|billing) cap (?:exceeded|exhausted)\b",
)
_COOLDOWN = re.compile(
    r"\b(?:retry\s+in\s+|retry[-_ ]?after[\"']?\s*[:=]\s*[\"']?"
    r"|retry[-_ ]?delay[\"']?\s*[:=]\s*[\"']?)"
    r"(?P<delay>\d+(?:\.\d+)?)\s*(?P<unit>milliseconds?|ms|minutes?|min|seconds?|secs?|s)?\b",
)


def provider_cooling_down(text: str, retry_pause: float) -> bool:
    """Only explicit exhausted quotas or cooldowns longer than the normal retry."""
    text = text.lower()
    if _HARD_QUOTA.search(text):
        return True
    for match in _COOLDOWN.finditer(text):
        delay = float(match["delay"])
        unit = match["unit"] or "s"  # numerical HTTP Retry-After is seconds
        if unit.startswith("min"):
            delay *= 60
        elif unit == "ms" or unit.startswith("millisecond"):
            delay /= 1000
        if delay > retry_pause:
            return True
    return False
