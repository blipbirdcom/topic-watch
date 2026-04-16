"""Notifications: Telegram, WhatsApp (Green API), Grafana Loki, XO (OTLP)."""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

UTC = timezone.utc
TIMEOUT = 15


def _now() -> datetime:
    return datetime.now(UTC)


# ── Delivery channels ─────────────────────────────────────────────────────────

def telegram_send(text: str, env: dict) -> bool:
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = env.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    ok = True
    for chunk in [text[i: i + 4000] for i in range(0, len(text), 4000)]:
        resp = requests.post(url, json={"chat_id": chat_id, "text": chunk}, timeout=TIMEOUT)
        if not resp.ok:
            ok = False
    return ok


def whatsapp_send(text: str, env: dict) -> bool:
    """Send via Green API (https://green-api.com — free tier 100 msg/day)."""
    instance = env.get("GREEN_API_INSTANCE", "").strip()
    token = env.get("GREEN_API_TOKEN", "").strip()
    chat_id = env.get("GREEN_API_CHAT_ID", "").strip()
    if not all([instance, token, chat_id]):
        return False
    ok = True
    for chunk in [text[i: i + 4000] for i in range(0, len(text), 4000)]:
        url = f"https://api.green-api.com/waInstance{instance}/sendMessage/{token}"
        try:
            resp = requests.post(
                url,
                json={"chatId": chat_id, "message": chunk, "linkPreview": False},
                timeout=TIMEOUT,
            )
            if not resp.ok:
                ok = False
        except Exception as exc:
            print(f"WARN whatsapp: {exc}", file=sys.stderr)
            ok = False
    return ok


def push_loki(message: str, labels: dict, env: dict, cfg: dict) -> bool:
    loki_url = env.get("GRAFANA_LOKI_URL") or env.get("LOKI_URL")
    loki_user = env.get("GRAFANA_LOKI_USER") or env.get("LOKI_USER")
    loki_token = env.get("GRAFANA_CLOUD_TOKEN") or env.get("LOKI_TOKEN")
    if not all([loki_url, loki_user, loki_token]):
        return False
    slug = cfg.get("project_slug", "topic-watch")
    stream = {"job": slug, **labels}
    payload = {"streams": [{"stream": stream, "values": [[str(time.time_ns()), message]]}]}
    try:
        resp = requests.post(
            loki_url.rstrip("/") + "/loki/api/v1/push",
            auth=(loki_user, loki_token),
            headers={"Content-Type": "application/json"},
            data=json.dumps(payload),
            timeout=TIMEOUT,
        )
        return resp.ok
    except Exception:
        return False


def push_xo(row: sqlite3.Row, env: dict, cfg: dict) -> bool:
    """Push an item as an OTLP log record to the local OpenTelemetry collector."""
    slug = cfg.get("project_slug", "topic-watch")
    payload = {
        "resourceLogs": [{
            "resource": {
                "attributes": [
                    {"key": "service.name", "value": {"stringValue": slug}},
                ]
            },
            "scopeLogs": [{
                "scope": {"name": slug, "version": "1.0"},
                "logRecords": [{
                    "timeUnixNano": str(time.time_ns()),
                    "severityText": row["risk"].upper(),
                    "body": {"stringValue": json.dumps({
                        "title": row["title"],
                        "snippet": row["snippet"],
                        "url": row["url"],
                        "domain": row["domain"],
                        "tone": row["tone"],
                        "risk": row["risk"],
                        "query": row["query_text"],
                        "source": row["source"],
                    }, ensure_ascii=False)},
                    "attributes": [
                        {"key": "job",         "value": {"stringValue": slug}},
                        {"key": "tone",        "value": {"stringValue": row["tone"]}},
                        {"key": "risk",        "value": {"stringValue": row["risk"]}},
                        {"key": "domain",      "value": {"stringValue": row["domain"] or "unknown"}},
                        {"key": "source_type", "value": {"stringValue": row["source_type"]}},
                    ],
                }],
            }],
        }]
    }
    try:
        resp = requests.post("http://127.0.0.1:4318/v1/logs", json=payload, timeout=TIMEOUT)
        return resp.ok
    except Exception:
        return False


# ── Formatting ────────────────────────────────────────────────────────────────

_ICON_MAP = {"critical": "🚨", "high": "🔴", "medium": "🟠", "low": "🔵"}


def format_batches(items: list[sqlite3.Row], cfg: dict, max_chars: int = 3800) -> list[str]:
    """Split items into Telegram-sized message batches, ordered by risk."""
    project_name = cfg.get("project_name", "Topic Watch")
    parts = []
    for risk, icon in _ICON_MAP.items():
        count = sum(1 for r in items if r["risk"] == risk)
        if count:
            parts.append(f"{icon}×{count}")
    header = f"{project_name} | " + "  ".join(parts)

    batches: list[str] = []
    current: list[str] = [header, ""]
    current_len = len(header) + 1

    for row in items:
        icon = _ICON_MAP.get(row["risk"], "🔵")
        domain = (row["domain"] or row["source"] or "").replace("www.", "")
        block = [f"{icon} {row['title']}", f"{domain} — {row['url']}", ""]
        block_len = sum(len(line) + 1 for line in block)
        if current_len + block_len > max_chars and len(current) > 2:
            batches.append("\n".join(current).strip())
            current = [f"(suite) {header}", ""]
            current_len = len(current[0]) + 1
        current.extend(block)
        current_len += block_len

    if len(current) > 2:
        batches.append("\n".join(current).strip())
    return batches or [header]


# ── Modes ─────────────────────────────────────────────────────────────────────

def alert_mode(
    conn: sqlite3.Connection,
    env: dict,
    cfg: dict,
    send_telegram: bool = False,
    send_whatsapp: bool = False,
    push_loki_flag: bool = False,
    push_xo_flag: bool = False,
) -> str:
    """Send all undelivered items. Critical items get a separate urgent message first."""
    cutoff = (_now() - timedelta(hours=48)).isoformat()
    rows = conn.execute(
        "SELECT * FROM items WHERE delivered_at IS NULL AND discovered_at >= ? "
        "ORDER BY CASE risk WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, "
        "discovered_at DESC",
        (cutoff,),
    ).fetchall()

    project_name = cfg.get("project_name", "Topic Watch")
    if not rows:
        msg = f"{project_name}: aucun nouveau signalement."
        if push_loki_flag:
            push_loki(msg, {"status": "idle", "risk": "low"}, env, cfg)
        return msg

    # Critical rows → separate urgent message
    critical_rows = [r for r in rows if r["risk"] == "critical"]
    if critical_rows:
        lines = [f"🚨 {project_name} — CRITIQUE", ""]
        for row in critical_rows:
            domain = (row["domain"] or row["source"] or "").replace("www.", "")
            lines += [f"🚨 {row['title']}", f"{domain} — {row['url']}", ""]
        urgent_text = "\n".join(lines).strip()
        if send_telegram:
            telegram_send(urgent_text, env)
        if send_whatsapp:
            whatsapp_send(urgent_text, env)

    # Remaining rows
    non_critical = [r for r in rows if r["risk"] != "critical"] if critical_rows else rows
    for batch in (format_batches(non_critical, cfg) if non_critical else []):
        if send_telegram:
            telegram_send(batch, env)
        if send_whatsapp:
            whatsapp_send(batch, env)

    sent_at = _now().isoformat()
    for row in rows:
        conn.execute(
            "UPDATE items SET alert_sent_at=?, delivered_at=? WHERE item_hash=?",
            (sent_at, sent_at, row["item_hash"]),
        )
        if push_loki_flag:
            push_loki(
                f"title={row['title']} url={row['url']}",
                {"status": "new", "tone": row["tone"], "risk": row["risk"]},
                env,
                cfg,
            )
        if push_xo_flag and push_xo(row, env, cfg):
            conn.execute(
                "UPDATE items SET xo_pushed_at=? WHERE item_hash=?",
                (sent_at, row["item_hash"]),
            )
    conn.commit()
    return format_batches(rows, cfg)[0]


def digest_mode(
    conn: sqlite3.Connection,
    window_hours: int,
    cfg: dict,
    cron_output_dir: Path | None = None,
) -> str:
    """Return a human-readable digest of undelivered items in the last *window_hours*."""
    since = (_now() - timedelta(hours=window_hours)).isoformat()
    rows = conn.execute(
        "SELECT * FROM items WHERE discovered_at >= ? AND delivered_at IS NULL "
        "ORDER BY CASE risk WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, discovered_at DESC",
        (since,),
    ).fetchall()

    project_name = cfg.get("project_name", "Topic Watch")
    slug = cfg.get("project_slug", "topic-watch")
    timestamp = _now().strftime("%Y-%m-%d %H:%M UTC")

    if not rows:
        text = (
            f"{project_name} Digest ({timestamp})\n"
            f"Fenêtre: {window_hours}h\n"
            "Aucun signalement non envoyé."
        )
    else:
        by_tone = Counter(r["tone"] for r in rows)
        by_risk = Counter(r["risk"] for r in rows)
        by_domain = Counter((r["domain"] or r["source"]) for r in rows)
        lines = [
            f"{project_name} Digest ({timestamp})",
            f"Fenêtre: {window_hours}h",
            (
                f"Volume: {len(rows)} | "
                f"critical={by_risk.get('critical', 0)} "
                f"high={by_risk.get('high', 0)} "
                f"medium={by_risk.get('medium', 0)} "
                f"low={by_risk.get('low', 0)}"
            ),
            (
                f"Tonalité: positif={by_tone.get('positif', 0)} "
                f"neutre={by_tone.get('neutre', 0)} "
                f"negatif={by_tone.get('negatif', 0)}"
            ),
            "Top sources: " + ", ".join(f"{d} ({c})" for d, c in by_domain.most_common(5)),
            "",
        ]
        for row in rows[:15]:
            icon = _ICON_MAP.get(row["risk"], "🔵")
            lines += [
                f"{icon} {row['title']}",
                f"  {row['domain'] or row['source']} | {row['tone']} | {row['risk']}",
                f"  {row['url']}",
            ]
        text = "\n".join(lines)

        sent_at = _now().isoformat()
        bucket = _now().strftime("%Y-%m-%d-%H%M")
        for row in rows:
            conn.execute(
                "UPDATE items SET delivered_at=?, digest_bucket=? WHERE item_hash=?",
                (sent_at, bucket, row["item_hash"]),
            )
        conn.commit()

    if cron_output_dir:
        cron_output_dir.mkdir(parents=True, exist_ok=True)
        out = cron_output_dir / (_now().strftime("%Y-%m-%d-%H%M") + f"-{slug}-digest.txt")
        out.write_text(text, encoding="utf-8")

    return text
