"""SQLite persistence for collected items."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

UTC = timezone.utc


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            item_hash     TEXT PRIMARY KEY,
            source        TEXT NOT NULL,
            source_type   TEXT NOT NULL,
            query_text    TEXT NOT NULL,
            title         TEXT NOT NULL,
            snippet       TEXT,
            url           TEXT NOT NULL,
            domain        TEXT,
            published_at  TEXT,
            discovered_at TEXT NOT NULL,
            tone          TEXT NOT NULL,
            risk          TEXT NOT NULL,
            alert_sent_at TEXT,
            delivered_at  TEXT,
            xo_pushed_at  TEXT,
            digest_bucket TEXT,
            raw_json      TEXT
        )
        """
    )
    # Migration: add columns added after initial schema
    existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(items)").fetchall()}
    for col in ("delivered_at", "xo_pushed_at"):
        if col not in existing_cols:
            conn.execute(f"ALTER TABLE items ADD COLUMN {col} TEXT")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_discovered_at ON items(discovered_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_alert_sent_at  ON items(alert_sent_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_delivered_at   ON items(delivered_at)")
    conn.commit()
    return conn


def upsert_items(
    conn: sqlite3.Connection,
    items: list,
    output_dir: Path,
    project_slug: str,
) -> tuple[list, int]:
    """Persist items, skip duplicates. Write JSONL snapshot. Return (new_items, total)."""
    new_items: list = []
    for item in items:
        raw_json = json.dumps(item.__dict__, ensure_ascii=False)

        # Exact URL match → hard duplicate
        if conn.execute("SELECT 1 FROM items WHERE url=?", (item.url,)).fetchone():
            continue

        # Hash or (source, title) match
        existing = conn.execute(
            "SELECT 1 FROM items WHERE item_hash=? OR (lower(source)=lower(?) AND lower(title)=lower(?))",
            (item.item_hash, item.source, item.title),
        ).fetchone()

        if existing is None:
            conn.execute(
                """
                INSERT INTO items
                    (item_hash, source, source_type, query_text, title, snippet, url, domain,
                     published_at, discovered_at, tone, risk, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.item_hash,
                    item.source,
                    item.source_type,
                    item.query,
                    item.title,
                    item.snippet,
                    item.url,
                    item.domain,
                    item.published_at,
                    item.discovered_at,
                    item.tone,
                    item.risk,
                    raw_json,
                ),
            )
            new_items.append(item)

    conn.commit()

    # Always write a JSONL snapshot of *all* collected items this run
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out_path = output_dir / f"{project_slug}-{ts}.jsonl"
    with out_path.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item.__dict__, ensure_ascii=False) + "\n")

    return new_items, len(items)
