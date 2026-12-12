"""Git worktree inspection and management service for Kush UI Tool."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess
from typing import Any

from core.fs_utils import validate_safe_id

_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/\-]+$")


def get_workspace_root(root: Path | None = None) -> Path:
    """Return the workspace root directory containing git repositories."""
    if root is not None:
        return root.resolve()
    env = os.environ.get("KUSH_WORKSPACE_DIR", "").strip()
    if env:
        return Path(env).resolve()
    return Path("/home/odoo/Workspace").resolve()


def _run_git(repo: Path, args: list[str], timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
    """Run git in `repo` safely without a shell."""
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def discover_git_repos(root: Path | None = None) -> list[Path]:
    """Discover top-level non-symlink git repositories under the workspace root."""
    ws = get_workspace_root(root)
    if not ws.is_dir():
        return []
    repos: list[Path] = []
    for entry in sorted(ws.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_symlink() or not entry.is_dir() or entry.name.startswith("."):
            continue
        if (entry / ".git").is_dir():
            repos.append(entry)
    return repos


def parse_worktree_porcelain(raw: str) -> list[dict[str, Any]]:
    """Parse `git worktree list --porcelain` output into structured dicts."""
    blocks = [b for b in raw.strip().split("\n\n") if b.strip()]
    items: list[dict[str, Any]] = []
    for idx, block in enumerate(blocks):
        entry: dict[str, Any] = {
            "path": "",
            "head": "",
            "branch": "(detached)",
            "is_main": idx == 0,
            "bare": False,
            "locked": False,
            "prunable": False,
        }
        for line in block.splitlines():
            if line.startswith("worktree "):
                entry["path"] = line[len("worktree "):].strip()
            elif line.startswith("HEAD "):
                entry["head"] = line[len("HEAD "):].strip()[:8]
            elif line.startswith("branch "):
                ref = line[len("branch "):].strip()
                entry["branch"] = ref.removeprefix("refs/heads/")
            elif line == "bare":
                entry["bare"] = True
            elif line == "locked" or line.startswith("locked "):
                entry["locked"] = True
            elif line == "prunable" or line.startswith("prunable "):
                entry["prunable"] = True
        if entry["path"]:
            items.append(entry)
    return items


def list_worktrees(root: Path | None = None) -> dict[str, Any]:
    """Return repositories and all linked worktrees in the workspace."""
    ws = get_workspace_root(root)
    repos_out: list[dict[str, Any]] = []
    flat: list[dict[str, Any]] = []
    for repo in discover_git_repos(ws):
        res = _run_git(repo, ["worktree", "list", "--porcelain"])
        if res.returncode != 0:
            continue
        wts = parse_worktree_porcelain(res.stdout)
        for wt in wts:
            wt_path = Path(wt["path"])
            exists = wt_path.is_dir()
            dirty_count = 0
            if exists and not wt["bare"]:
                st = _run_git(wt_path, ["status", "--porcelain=v1"], timeout=5.0)
                if st.returncode == 0:
                    dirty_count = len([ln for ln in st.stdout.splitlines() if ln.strip()])
            row = {
                **wt,
                "repo": repo.name,
                "exists": exists,
                "dirty_count": dirty_count,
            }
            flat.append(row)
        repos_out.append({"name": repo.name, "path": str(repo), "worktree_count": len(wts)})
    return {"workspace": str(ws), "repos": repos_out, "worktrees": flat}


def _resolve_repo(repo_name: str, root: Path | None = None) -> tuple[Path, Path]:
    ws = get_workspace_root(root)
    validate_safe_id(repo_name, "repo")
    repo = (ws / repo_name).resolve()
    if not repo.is_relative_to(ws) or not (repo / ".git").is_dir():
        raise FileNotFoundError(f"Repository '{repo_name}' not found")
    return ws, repo


def add_worktree(
    repo_name: str,
    branch: str,
    target_path: str,
    create_branch: bool = False,
    base_ref: str = "",
    root: Path | None = None,
) -> dict[str, Any]:
    """Create a new git worktree inside the workspace root."""
    ws, repo = _resolve_repo(repo_name, root)
    clean_branch = branch.strip()
    if not clean_branch or clean_branch.startswith("-") or not _BRANCH_RE.match(clean_branch):
        raise ValueError("Invalid branch name")

    raw_target = target_path.strip()
    if not raw_target:
        raise ValueError("Target path is required")
    cand = Path(raw_target)
    resolved_target = (ws / cand).resolve() if not cand.is_absolute() else cand.resolve()
    if resolved_target == ws or not resolved_target.is_relative_to(ws):
        raise ValueError("Target path must stay inside workspace")
    if resolved_target.exists() and any(resolved_target.iterdir()):
        raise ValueError("Target directory already exists and is not empty")

    args = ["worktree", "add"]
    if create_branch:
        args.extend(["-b", clean_branch, str(resolved_target)])
        clean_base = base_ref.strip()
        if clean_base:
            if clean_base.startswith("-") or not _BRANCH_RE.match(clean_base):
                raise ValueError("Invalid base ref")
            args.append(clean_base)
    else:
        args.extend([str(resolved_target), clean_branch])

    res = _run_git(repo, args, timeout=30.0)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "git worktree add failed")
    return {"repo": repo.name, "path": str(resolved_target), "branch": clean_branch}


def remove_worktree(
    repo_name: str,
    wt_path: str,
    force: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    """Remove a non-main worktree belonging to `repo_name`."""
    ws, repo = _resolve_repo(repo_name, root)
    resolved = Path(wt_path).resolve()
    if not resolved.is_relative_to(ws):
        raise ValueError("Worktree path outside workspace")

    listed = _run_git(repo, ["worktree", "list", "--porcelain"])
    wts = parse_worktree_porcelain(listed.stdout)
    match = next((w for w in wts if Path(w["path"]).resolve() == resolved), None)
    if match is None:
        raise FileNotFoundError(f"Worktree not registered in '{repo.name}'")
    if match["is_main"]:
        raise ValueError("Cannot remove the main repository worktree")

    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    args.append(str(resolved))
    res = _run_git(repo, args, timeout=20.0)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "git worktree remove failed")
    return {"repo": repo.name, "removed": str(resolved)}


def prune_worktrees(repo_name: str, root: Path | None = None) -> dict[str, Any]:
    """Prune stale worktree metadata for `repo_name`."""
    _, repo = _resolve_repo(repo_name, root)
    res = _run_git(repo, ["worktree", "prune"], timeout=10.0)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "git worktree prune failed")
    return {"repo": repo.name, "pruned": True}


def worktrees_fingerprint(root: Path | None = None) -> str:
    """Stat-only fingerprint of `.git/worktrees` mtimes across workspace repos."""
    parts: list[str] = []
    for repo in discover_git_repos(root):
        wt_dir = repo / ".git" / "worktrees"
        try:
            st = wt_dir.stat()
            parts.append(f"{repo.name}:{st.st_mtime_ns}")
        except OSError:
            parts.append(f"{repo.name}:0")
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]
