"""Persistence for user-defined session pins, tags, and custom titles."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Any

from core.fs_utils import read_json_dict, write_json

DEFAULT_META_PATH = Path.home() / ".config" / "agent-session-manager" / "session_meta.json"
_META_LOCK = threading.Lock()


def _meta_key(provider: str, session_id: str) -> str:
    return f"{provider}:{session_id}"


def _overlay_record(session: Any, rec: dict[str, Any]) -> None:
    if "pinned" in rec:
        session.pinned = bool(rec["pinned"])
    if isinstance(rec.get("tags"), list):
        session.tags = [str(t).strip()[:32] for t in rec["tags"] if str(t).strip()]
    if isinstance(rec.get("title"), str) and rec["title"].strip():
        session.title = rec["title"].strip()[:160]


def apply_session_meta(session: Any, meta_path: Path = DEFAULT_META_PATH) -> Any:
    """Overlay saved `pinned`, `tags`, and `title` onto a SessionSummary or SessionDetail."""
    rec = read_json_dict(meta_path).get(_meta_key(session.provider, session.id))
    if isinstance(rec, dict):
        _overlay_record(session, rec)
    return session


def apply_sessions_meta(sessions: list[Any], meta_path: Path = DEFAULT_META_PATH) -> list[Any]:
    data = read_json_dict(meta_path)
    if not data:
        return sessions
    for s in sessions:
        rec = data.get(_meta_key(s.provider, s.id))
        if isinstance(rec, dict):
            _overlay_record(s, rec)
    return sessions


def update_session_meta(
    provider: str,
    session_id: str,
    pinned: bool | None = None,
    tags: list[str] | None = None,
    title: str | None = None,
    meta_path: Path = DEFAULT_META_PATH,
) -> dict[str, Any]:
    with _META_LOCK:
        data = read_json_dict(meta_path)
        key = _meta_key(provider, session_id)
        rec = dict(data.get(key) or {})
        if pinned is not None:
            rec["pinned"] = bool(pinned)
        if tags is not None:
            rec["tags"] = sorted({str(t).strip()[:32] for t in tags if str(t).strip()})
        if title is not None:
            clean_title = title.strip()[:160]
            if clean_title:
                rec["title"] = clean_title
            else:
                rec.pop("title", None)
        if rec.get("pinned") or rec.get("tags") or rec.get("title"):
            data[key] = rec
        else:
            data.pop(key, None)
        write_json(meta_path, data)
        return rec
