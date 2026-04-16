"""Article relevance, tone, and risk classification driven by config."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

UTC = timezone.utc

# Detect clearly stale articles
_OLD_YEAR_RE = re.compile(r"\b(200[0-9]|201[0-9]|202[0-5])\b")
_DAYS_AGO_RE = re.compile(r"\b([2-9]\d*|[1-9]\d+)\s+days?\s+ago\b", re.IGNORECASE)
_JOURS_RE = re.compile(r"\bil\s+y\s+a\s+([2-9]\d*|[1-9]\d+)\s+jours?\b", re.IGNORECASE)


def event_relevant(text: str, cfg: dict) -> bool:
    """Return True when *text* matches the topic defined in *cfg*.

    Matching logic (in priority order):
    1. Any standalone_trigger present as substring → True.
    2. Count of anchor_terms present >= anchor_score_threshold → True.
    """
    t = text.lower()

    for trigger in cfg.get("standalone_triggers", []):
        if str(trigger).lower() in t:
            return True

    anchors = cfg.get("anchor_terms", [])
    threshold = int(cfg.get("anchor_score_threshold", 2))
    if anchors:
        score = sum(1 for a in anchors if str(a).lower() in t)
        if score >= threshold:
            return True

    return False


def classify_tone(text: str, cfg: dict) -> str:
    t = text.lower()
    pos = sum(1 for term in cfg.get("positive_terms", []) if str(term).lower() in t)
    neg = sum(1 for term in cfg.get("negative_terms", []) if str(term).lower() in t)
    if pos > neg:
        return "positif"
    if neg > pos:
        return "negatif"
    return "neutre"


def classify_risk(text: str, cfg: dict) -> str:
    t = text.lower()

    # Explicit actor overrides take priority
    for actor, level in (cfg.get("risk_overrides") or {}).items():
        if str(actor).lower() in t and level in ("critical", "high", "medium", "low"):
            return level

    # Mobilization signals → critical
    mob_hits = sum(1 for s in cfg.get("mobilization_signals", []) if str(s).lower() in t)
    if mob_hits >= 1:
        return "critical"

    # Risk terms scoring
    hits = sum(1 for term in cfg.get("risk_terms", []) if str(term).lower() in t)
    if hits >= 3:
        return "high"
    if hits >= 1:
        return "medium"
    return "low"


def likely_recent(
    source_type: str,  # noqa: ARG001 — reserved for future source-specific rules
    title: str,
    snippet: str,
    url: str,
    published_at: str | None,
    max_age_days: int = 1,
) -> bool:
    """Return False for articles that are clearly older than today."""
    now = datetime.now(UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    if published_at:
        try:
            dt = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
            # Reject articles timestamped in the future (clock skew)
            if dt > now + timedelta(hours=1):
                return False
            return dt >= today
        except Exception:
            pass

    text = f"{title} {snippet} {url}".lower()
    if _OLD_YEAR_RE.search(text):
        return False
    if _DAYS_AGO_RE.search(snippet.lower()) or _JOURS_RE.search(snippet.lower()):
        return False
    return True
