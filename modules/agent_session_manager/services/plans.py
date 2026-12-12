"""Secure discovery and reading of Markdown plans and scratchpads across CLIs."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from modules.agent_session_manager.services.trash import safe_subpath, validate_safe_id

MAX_PLAN_BYTES = 1_048_576  # 1 MB read cap

DEFAULT_PLAN_ROOTS: dict[str, Path] = {
    "agy": Path.home() / ".gemini" / "antigravity-cli" / "brain",
    "claude": Path.home() / ".claude" / "plans",
    "gemini": Path.home() / ".gemini" / "tmp",
}


def _iso_mtime(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return ""


def _extract_md_title(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for _ in range(12):
                line = fh.readline()
                if not line:
                    break
                stripped = line.strip()
                if stripped.startswith("#"):
                    return stripped.lstrip("#").strip()[:120]
    except OSError:
        pass
    return path.stem.replace("_", " ").replace("-", " ")


def _claude_slug_map(claude_base: Path) -> dict[str, str]:
    """Map Claude plan slug -> session_id by scanning project JSONL files."""
    slug_to_sid: dict[str, str] = {}
    projects_dir = claude_base / "projects"
    if not projects_dir.is_dir():
        return slug_to_sid
    slug_re = re.compile(r'"slug"\s*:\s*"([A-Za-z0-9_.-]+)"')
    for proj in projects_dir.iterdir():
        if not proj.is_dir() or proj.is_symlink():
            continue
        for jf in proj.glob("*.jsonl"):
            if jf.is_symlink():
                continue
            try:
                with jf.open("r", encoding="utf-8", errors="replace") as fh:
                    head = fh.read(32768)
            except OSError:
                continue
            for m in slug_re.finditer(head):
                slug_to_sid.setdefault(m.group(1), jf.stem)
    return slug_to_sid


def _safe_md_record(provider: str, scope: str, md_file: Path, session_id: str = "") -> dict[str, Any] | None:
    if md_file.is_symlink() or not md_file.is_file() or md_file.suffix.lower() != ".md":
        return None
    try:
        size = md_file.stat().st_size
    except OSError:
        return None
    return {
        "provider": provider,
        "scope": scope,
        "filename": md_file.name,
        "title": _extract_md_title(md_file),
        "session_id": session_id,
        "size_bytes": size,
        "updated_at": _iso_mtime(md_file),
    }


def list_plans(
    plan_roots: dict[str, Path] | None = None,
    claude_base: Path | None = None,
    provider: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    """List Markdown plans and scratchpads without following symlinks."""
    roots = plan_roots or DEFAULT_PLAN_ROOTS
    items: list[dict[str, Any]] = []

    if (not provider or provider == "agy") and roots.get("agy") and roots["agy"].is_dir():
        agy_root = roots["agy"]
        for conv_dir in sorted(agy_root.iterdir()):
            if conv_dir.is_symlink() or not conv_dir.is_dir():
                continue
            sid = conv_dir.name
            for md_file in sorted(conv_dir.glob("*.md")):
                rec = _safe_md_record("agy", sid, md_file, session_id=sid)
                if rec:
                    items.append(rec)
            scratch_dir = conv_dir / "scratch"
            if scratch_dir.is_dir() and not scratch_dir.is_symlink():
                for md_file in sorted(scratch_dir.glob("*.md")):
                    rec = _safe_md_record("agy", f"{sid}__scratch", md_file, session_id=sid)
                    if rec:
                        items.append(rec)

    if (not provider or provider == "claude") and roots.get("claude") and roots["claude"].is_dir():
        c_plans = roots["claude"]
        slug_map = _claude_slug_map(claude_base or c_plans.parent)
        for md_file in sorted(c_plans.glob("*.md")):
            sid = slug_map.get(md_file.stem, "")
            rec = _safe_md_record("claude", "plans", md_file, session_id=sid)
            if rec:
                items.append(rec)

    if (not provider or provider == "gemini") and roots.get("gemini") and roots["gemini"].is_dir():
        g_root = roots["gemini"]
        for proj_dir in sorted(g_root.iterdir()):
            if proj_dir.is_symlink() or not proj_dir.is_dir():
                continue
            for md_file in sorted(proj_dir.glob("*.md")):
                rec = _safe_md_record("gemini", proj_dir.name, md_file, session_id="")
                if rec:
                    items.append(rec)

    items.sort(key=lambda r: r.get("updated_at", ""), reverse=True)
    if query:
        needle = query.lower()
        items = [
            r for r in items
            if needle in r["title"].lower()
            or needle in r["filename"].lower()
            or needle in r["session_id"].lower()
        ]
    return items


def read_plan(
    provider: str,
    scope: str,
    filename: str,
    plan_roots: dict[str, Path] | None = None,
) -> dict[str, Any] | None:
    """Safely read a single .md plan/scratchpad inside the allowed provider root."""
    validate_safe_id(provider, "provider")
    validate_safe_id(scope, "scope")
    validate_safe_id(filename, "filename")
    if not filename.lower().endswith(".md"):
        raise ValueError("Only .md files can be previewed.")

    roots = plan_roots or DEFAULT_PLAN_ROOTS
    root = roots.get(provider)
    if not root or not root.is_dir():
        return None

    if provider == "agy":
        if scope.endswith("__scratch"):
            sid = scope[: -len("__scratch")]
            validate_safe_id(sid, "session_id")
            target = safe_subpath(root, sid, "scratch", filename)
        else:
            target = safe_subpath(root, scope, filename)
        session_id = scope[: -len("__scratch")] if scope.endswith("__scratch") else scope
    elif provider == "claude":
        if scope != "plans":
            raise ValueError("Invalid scope for claude plans")
        target = safe_subpath(root, filename)
        session_id = ""
    elif provider == "gemini":
        target = safe_subpath(root, scope, filename)
        session_id = ""
    else:
        raise ValueError(f"Unsupported provider: {provider}")

    if target.is_symlink() or not target.is_file():
        return None
    size = target.stat().st_size
    if size > MAX_PLAN_BYTES:
        raise ValueError("Plan file exceeds 1 MB preview limit.")

    content = target.read_text(encoding="utf-8", errors="replace")
    return {
        "provider": provider,
        "scope": scope,
        "filename": filename,
        "title": _extract_md_title(target),
        "session_id": session_id,
        "size_bytes": size,
        "updated_at": _iso_mtime(target),
        "content": content,
    }


def linked_plans_for_session(
    provider: str,
    session_id: str,
    plan_roots: dict[str, Path] | None = None,
    claude_base: Path | None = None,
) -> list[dict[str, Any]]:
    """Return all .md plans/scratchpads linked to a specific session."""
    validate_safe_id(provider, "provider")
    validate_safe_id(session_id, "session_id")
    all_items = list_plans(plan_roots=plan_roots, claude_base=claude_base, provider=provider)
    return [item for item in all_items if item.get("session_id") == session_id]
