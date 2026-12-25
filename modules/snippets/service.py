"""Persistent prompt and command snippets service for Agent Session Manager."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import threading
import time
from typing import Any
import uuid

from core.fs_utils import validate_safe_id, write_json
from core.settings import config_dir, env_setting

VALID_CATEGORIES = ("odoo", "git", "sql", "prompt", "shell")
_VAR_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}")
_LOCK = threading.Lock()


def get_snippets_file(path: Path | None = None) -> Path:
    """Return the snippets JSON storage path."""
    if path is not None:
        return path
    env = env_setting("SNIPPETS_FILE")
    if env:
        return Path(env)
    return config_dir() / "snippets.json"


def extract_vars(body: str) -> list[str]:
    """Return unique `{{var}}` placeholder names in order of first appearance."""
    seen: set[str] = set()
    out: list[str] = []
    for match in _VAR_RE.finditer(body or ""):
        name = match.group(1)
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


class SnippetStoreCorrupt(RuntimeError):
    """The snippets file exists but cannot be read as a JSON list; it must not be overwritten."""


def _read_all(path: Path | None = None) -> list[dict[str, Any]]:
    fp = get_snippets_file(path)
    if not fp.exists():
        return []
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SnippetStoreCorrupt(f"Cannot read {fp}: {exc}. Fix or move the file; nothing was changed.") from exc
    if not isinstance(raw, list):
        raise SnippetStoreCorrupt(f"{fp} does not hold a JSON list. Fix or move the file; nothing was changed.")
    return [dict(item) for item in raw if isinstance(item, dict)]


def _write_all(items: list[dict[str, Any]], path: Path | None = None) -> None:
    fp = get_snippets_file(path)
    write_json(fp, items)


def list_snippets(
    category: str = "all",
    query: str = "",
    path: Path | None = None,
) -> list[dict[str, Any]]:
    """List saved snippets filtered by category and search text."""
    with _LOCK:
        items = _read_all(path)
    cat = category.strip().lower() or "all"
    q = query.strip().lower()
    out: list[dict[str, Any]] = []
    for item in items:
        item_cat = str(item.get("category") or "shell").lower()
        if cat != "all" and item_cat != cat:
            continue
        tags = [str(t) for t in (item.get("tags") or [])]
        haystack = f"{item.get('title', '')} {item.get('body', '')} {' '.join(tags)} {item_cat}".lower()
        if q and q not in haystack:
            continue
        out.append({**item, "vars": extract_vars(str(item.get("body") or ""))})
    out.sort(key=lambda s: float(s.get("updated_at") or 0), reverse=True)
    return out


def _normalize_payload(title: str, body: str, category: str, tags: list[str] | None) -> dict[str, Any]:
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Snippet title is required")
    clean_body = body.strip()
    if not clean_body:
        raise ValueError("Snippet body is required")
    clean_cat = category.strip().lower() or "shell"
    if clean_cat not in VALID_CATEGORIES:
        raise ValueError(f"Invalid category '{clean_cat}'")
    clean_tags = [t.strip() for t in (tags or []) if t and t.strip()][:10]
    return {
        "title": clean_title,
        "body": clean_body,
        "category": clean_cat,
        "tags": clean_tags,
    }


def create_snippet(
    title: str,
    body: str,
    category: str = "shell",
    tags: list[str] | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Create and persist a new snippet."""
    norm = _normalize_payload(title, body, category, tags)
    record = {
        "id": uuid.uuid4().hex[:12],
        **norm,
        "updated_at": time.time(),
    }
    with _LOCK:
        items = _read_all(path)
        items.append(record)
        _write_all(items, path)
    return {**record, "vars": extract_vars(record["body"])}


def update_snippet(
    snippet_id: str,
    title: str,
    body: str,
    category: str = "shell",
    tags: list[str] | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Update an existing snippet by ID."""
    validate_safe_id(snippet_id, "snippet_id")
    norm = _normalize_payload(title, body, category, tags)
    with _LOCK:
        items = _read_all(path)
        for idx, item in enumerate(items):
            if item.get("id") == snippet_id:
                updated = {"id": snippet_id, **norm, "updated_at": time.time()}
                items[idx] = updated
                _write_all(items, path)
                return {**updated, "vars": extract_vars(updated["body"])}
    raise FileNotFoundError(f"Snippet '{snippet_id}' not found")


def delete_snippet(snippet_id: str, path: Path | None = None) -> dict[str, Any]:
    """Delete a snippet by ID."""
    validate_safe_id(snippet_id, "snippet_id")
    with _LOCK:
        items = _read_all(path)
        kept = [item for item in items if item.get("id") != snippet_id]
        if len(kept) == len(items):
            raise FileNotFoundError(f"Snippet '{snippet_id}' not found")
        _write_all(kept, path)
    return {"deleted": snippet_id}


def snippets_fingerprint(path: Path | None = None) -> str:
    """Stat-only fingerprint of `snippets.json`."""
    fp = get_snippets_file(path)
    try:
        st = fp.stat()
        raw = f"{st.st_mtime_ns}:{st.st_size}"
    except OSError:
        raw = "missing"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
