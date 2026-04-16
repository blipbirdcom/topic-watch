"""Load and validate topic-watch configuration from YAML."""
from __future__ import annotations

from pathlib import Path

import yaml

_DEFAULTS: dict = {
    "project_name": "Topic Watch",
    "project_slug": "topic-watch",
    # Relevance filter
    "standalone_triggers": [],
    "anchor_terms": [],
    "anchor_score_threshold": 2,
    # Sentiment
    "positive_terms": [],
    "negative_terms": [],
    # Risk
    "risk_terms": [],
    "mobilization_signals": [],
    "risk_overrides": {},
    # Exclusions
    "excluded_url_patterns": [],
    # Search queries (by kind)
    "search_queries": {"news": [], "web": [], "twitter": [], "mobilization": []},
    # RSS feeds
    "hostile_rss_feeds": [],
    "news_rss_feeds": [],
    # Twitter accounts monitored by timeline
    "twitter_accounts": [],
    # Actor lists used to generate cross-queries
    "target_actors": [],
    "social_actors": [],
    # Terms placed in the "event" half of actor × event queries
    "event_join_terms": [],
}

_LIST_FIELDS = (
    "standalone_triggers",
    "anchor_terms",
    "positive_terms",
    "negative_terms",
    "risk_terms",
    "mobilization_signals",
    "excluded_url_patterns",
    "hostile_rss_feeds",
    "news_rss_feeds",
    "twitter_accounts",
    "target_actors",
    "social_actors",
    "event_join_terms",
)


def load(path: Path) -> dict:
    """Load a config YAML and fill missing keys with safe defaults."""
    raw: dict = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg: dict = dict(_DEFAULTS)
    cfg.update({k: v for k, v in raw.items() if v is not None})

    # Ensure search_queries sub-keys exist
    sq = cfg.get("search_queries") or {}
    for k in ("news", "web", "twitter", "mobilization"):
        sq.setdefault(k, [])
    cfg["search_queries"] = sq

    # Ensure all list fields are lists
    for field in _LIST_FIELDS:
        if not isinstance(cfg.get(field), list):
            cfg[field] = []

    if not isinstance(cfg.get("risk_overrides"), dict):
        cfg["risk_overrides"] = {}

    return cfg
