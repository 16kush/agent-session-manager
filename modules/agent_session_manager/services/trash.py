from __future__ import annotations

import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from core.fs_utils import read_json_dict, write_json

DEFAULT_TRASH_DIR = Path.home() / ".local" / "share" / "agent-session-trash"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def validate_safe_id(value: str, label: str = "id") -> str:
    """Reject empty, leading-dash, or path-traversal identifiers."""
    if not value or ".." in value or not SAFE_ID_RE.match(value):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def safe_subpath(root: Path, *parts: str) -> Path:
    """Resolve a path under `root` and ensure it cannot escape `root`."""
    resolved_root = root.resolve()
    target = resolved_root
    for part in parts:
        validate_safe_id(part, "path segment")
        target = target / part
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Path traversal blocked: {resolved_target}")
    return resolved_target


def path_size(path: Path) -> int:
    """Return recursive byte size of a file or directory without following symlinks."""
    if path.is_symlink() or not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _, files in os.walk(path, followlinks=False):
        for name in files:
            fp = Path(root) / name
            if fp.is_symlink():
                continue
            try:
                total += fp.stat().st_size
            except OSError:
                pass
    return total


def move_paths_to_trash(
    provider: str,
    session_id: str,
    paths: list[Path],
    trash_root: Path = DEFAULT_TRASH_DIR,
) -> tuple[int, Path | None]:
    """Move existing paths into a timestamped trash folder with a manifest."""
    validate_safe_id(provider, "provider")
    validate_safe_id(session_id, "session_id")
    existing = [p for p in paths if p.exists() and not p.is_symlink()]
    if not existing:
        return 0, None

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest_dir = safe_subpath(trash_root, f"{ts}_{provider}_{session_id}")
    dest_dir.mkdir(parents=True, exist_ok=True)

    freed = 0
    manifest_entries: list[dict[str, str]] = []
    for src in existing:
        freed += path_size(src)
        target = dest_dir / src.name
        if target.exists():
            target = dest_dir / f"{src.parent.name}_{src.name}"
        shutil.move(str(src), str(target))
        manifest_entries.append({"original": str(src), "trashed": str(target)})

    write_json(
        dest_dir / "manifest.json",
        {
            "provider": provider,
            "session_id": session_id,
            "trashed_at": ts,
            "entries": manifest_entries,
        },
    )
    return freed, dest_dir


def delete_paths_permanently(paths: list[Path]) -> int:
    """Permanently remove files or directories without following symlinks."""
    freed = 0
    for p in paths:
        if p.is_symlink() or not p.exists():
            continue
        freed += path_size(p)
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink(missing_ok=True)
    return freed


def list_trash(trash_root: Path = DEFAULT_TRASH_DIR) -> list[dict[str, object]]:
    """List trashed session folders with metadata from manifest.json."""
    if not trash_root.is_dir():
        return []
    items: list[dict[str, object]] = []
    for entry in sorted(trash_root.iterdir(), reverse=True):
        manifest_path = entry / "manifest.json"
        if entry.is_symlink() or not entry.is_dir() or not manifest_path.is_file():
            continue
        meta = read_json_dict(manifest_path)
        if not meta:
            continue
        items.append(
            {
                "trash_id": entry.name,
                "provider": meta.get("provider", ""),
                "session_id": meta.get("session_id", ""),
                "trashed_at": meta.get("trashed_at", ""),
                "size_bytes": path_size(entry),
                "entries": meta.get("entries", []),
            }
        )
    return items


def restore_from_trash(
    trash_id: str,
    trash_root: Path = DEFAULT_TRASH_DIR,
    allowed_roots: list[Path] | None = None,
) -> dict[str, object] | None:
    """Restore a trashed session back to its original paths.

    Every entry is checked before anything moves: the original path must lie under one of
    `allowed_roots` (the providers' folders) when given, and must not exist any more.
    Restoring over a file that exists again would silently replace newer data, so it
    raises FileExistsError instead and leaves the trash entry untouched.
    """
    src_dir = safe_subpath(trash_root, trash_id)
    manifest_path = src_dir / "manifest.json"
    if not src_dir.is_dir() or not manifest_path.is_file():
        return None
    meta = read_json_dict(manifest_path)
    roots = [r.resolve() for r in allowed_roots] if allowed_roots is not None else None

    moves: list[tuple[Path, Path]] = []
    conflicts: list[str] = []
    for item in meta.get("entries", []):
        trashed = Path(item["trashed"]).resolve()
        if not trashed.is_relative_to(src_dir.resolve()):
            raise ValueError("Invalid trashed path in manifest")
        original = Path(item["original"])
        if roots is not None and not any(original.resolve().is_relative_to(r) for r in roots):
            raise ValueError(f"Blocked restore outside the provider folders: {original}")
        if not trashed.exists() or trashed.is_symlink():
            continue
        if original.exists() or original.is_symlink():
            conflicts.append(str(original))
        moves.append((trashed, original))
    if conflicts:
        raise FileExistsError("Not restored, these paths exist again: " + ", ".join(conflicts))

    for trashed, original in moves:
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(trashed), str(original))
    shutil.rmtree(src_dir, ignore_errors=True)
    return {
        "trash_id": trash_id,
        "provider": meta.get("provider"),
        "session_id": meta.get("session_id"),
        "restored_paths": len(moves),
    }


def purge_trash(trash_id: str | None = None, trash_root: Path = DEFAULT_TRASH_DIR) -> int:
    """Permanently delete one trash entry or empty the entire trash directory."""
    if not trash_root.is_dir():
        return 0
    targets = [safe_subpath(trash_root, trash_id)] if trash_id else [p for p in trash_root.iterdir() if p.is_dir() and not p.is_symlink()]
    return delete_paths_permanently(targets)
