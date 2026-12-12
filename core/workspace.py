"""Shared workspace discovery and safe git execution helpers."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
GIT_READONLY_ENV = {**GIT_ENV, "GIT_OPTIONAL_LOCKS": "0"}
GIT_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,127}$")


def workspace_root(root: Path | None = None) -> Path:
    """Return the workspace root directory (`KUSH_WORKSPACE_DIR` or `~/Workspace`)."""
    if root is not None:
        return root.expanduser().resolve()
    env = os.environ.get("KUSH_WORKSPACE_DIR", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return (Path.home() / "Workspace").resolve()


def discover_repos(root: Path | None = None, depth: int = 2) -> list[Path]:
    """Discover git repositories under `root` up to `depth` levels (skipping symlinks/hidden dirs)."""
    base = workspace_root(root)
    if not base.is_dir():
        return []
    repos: list[Path] = []
    max_depth = max(1, min(depth, 4))

    def _walk(curr: Path, level: int) -> None:
        if level > max_depth:
            return
        try:
            entries = sorted(curr.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for entry in entries:
            if entry.is_symlink() or not entry.is_dir() or entry.name.startswith("."):
                continue
            if (entry / ".git").exists():
                repos.append(entry)
                continue
            _walk(entry, level + 1)

    _walk(base, 1)
    return repos


def validate_git_ref(value: str, field: str = "branch") -> str:
    """Validate a git branch or ref name to prevent flag injection and malformed refs."""
    cleaned = value.strip()
    if not cleaned or ".." in cleaned or cleaned.endswith("/") or cleaned.endswith(".lock") or not GIT_REF_RE.match(cleaned):
        raise ValueError(f"Invalid {field} name: {value!r}")
    return cleaned


def run_git(
    args: list[str],
    cwd: Path | None = None,
    timeout: int = 45,
    check: bool = False,
    read_only: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a non-interactive git command; `read_only=True` sets `GIT_OPTIONAL_LOCKS=0`."""
    cmd = ["git"]
    if cwd is not None:
        cmd.extend(["-C", str(cwd)])
    cmd.extend(args)
    env = GIT_READONLY_ENV if read_only else GIT_ENV
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout, check=check)
