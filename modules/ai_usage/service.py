"""Local AI usage aggregation across Claude, Gemini, and Antigravity sessions."""

from __future__ import annotations

from collections import defaultdict
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
from pathlib import Path
from typing import Any

from core.providers import get_shared_providers
from modules.agent_session_manager.providers.base import ProviderAdapter


def default_providers() -> list[ProviderAdapter]:
    """Return the shared local session provider adapters."""
    return list(get_shared_providers())


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def compute_usage(
    days: int = 30,
    providers: list[ProviderAdapter] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Aggregate session counts, message counts, and storage across local providers."""
    ref_now = now or datetime.now(timezone.utc)
    cutoff = None if days <= 0 else ref_now - timedelta(days=days)
    adapters = providers if providers is not None else default_providers()

    by_provider: dict[str, dict[str, int]] = defaultdict(lambda: {"sessions": 0, "messages": 0, "size_bytes": 0})
    by_project: dict[str, dict[str, int]] = defaultdict(lambda: {"sessions": 0, "messages": 0, "size_bytes": 0})
    by_day: dict[str, dict[str, int]] = defaultdict(lambda: {"sessions": 0, "messages": 0})

    total_sessions = 0
    total_messages = 0
    total_bytes = 0
    active_sessions = 0

    for adapter in adapters:
        try:
            sessions = adapter.list_sessions(include_archived=True, include_temp=False)
        except Exception:
            continue
        for s in sessions:
            dt = _parse_iso(s.updated_at or s.created_at)
            if cutoff is not None and (dt is None or dt < cutoff):
                continue
            total_sessions += 1
            total_messages += int(s.message_count or 0)
            total_bytes += int(s.size_bytes or 0)
            if s.status == "active":
                active_sessions += 1

            p_bucket = by_provider[s.provider]
            p_bucket["sessions"] += 1
            p_bucket["messages"] += int(s.message_count or 0)
            p_bucket["size_bytes"] += int(s.size_bytes or 0)

            proj = s.project or "(no project)"
            proj_bucket = by_project[proj]
            proj_bucket["sessions"] += 1
            proj_bucket["messages"] += int(s.message_count or 0)
            proj_bucket["size_bytes"] += int(s.size_bytes or 0)

            if dt is not None:
                day_key = dt.astimezone(timezone.utc).strftime("%Y-%m-%d")
                by_day[day_key]["sessions"] += 1
                by_day[day_key]["messages"] += int(s.message_count or 0)

    provider_rows = sorted(
        ({"provider": k, **v} for k, v in by_provider.items()),
        key=lambda r: (r["messages"], r["sessions"]),
        reverse=True,
    )
    project_rows = sorted(
        ({"project": k, **v} for k, v in by_project.items()),
        key=lambda r: (r["messages"], r["sessions"]),
        reverse=True,
    )[:10]

    series_days = min(days if days > 0 else 30, 30)
    daily_series = []
    for offset in range(series_days - 1, -1, -1):
        d = (ref_now - timedelta(days=offset)).astimezone(timezone.utc).strftime("%Y-%m-%d")
        daily_series.append({"date": d, **by_day.get(d, {"sessions": 0, "messages": 0})})

    return {
        "days": days,
        "totals": {
            "sessions": total_sessions,
            "messages": total_messages,
            "size_bytes": total_bytes,
            "active_sessions": active_sessions,
            "active_projects": len(by_project),
            "top_provider": provider_rows[0]["provider"] if provider_rows else "—",
        },
        "by_provider": provider_rows,
        "by_project": project_rows,
        "daily_series": daily_series,
    }


def export_usage_csv(summary: dict[str, Any]) -> str:
    """Serialize usage summary into a clean CSV report."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["section", "key", "sessions", "messages", "size_bytes"])
    for row in summary.get("by_provider", []):
        writer.writerow(["provider", row["provider"], row["sessions"], row["messages"], row["size_bytes"]])
    for row in summary.get("by_project", []):
        writer.writerow(["project", row["project"], row["sessions"], row["messages"], row["size_bytes"]])
    for row in summary.get("daily_series", []):
        writer.writerow(["day", row["date"], row["sessions"], row["messages"], ""])
    return buf.getvalue()


def usage_fingerprint() -> str:
    """Stat-only fingerprint across local provider session directories."""
    roots = (
        Path.home() / ".claude" / "projects",
        Path.home() / ".gemini" / "tmp",
        Path.home() / ".gemini" / "antigravity" / "conversations",
    )
    parts: list[str] = []
    for root in roots:
        try:
            parts.append(f"{root}:{root.stat().st_mtime_ns}")
        except OSError:
            parts.append(f"{root}:0")
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]
