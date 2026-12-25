"""Discovery, status inspection, and safe execution wrapper for git-helper.sh."""

from __future__ import annotations

import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import time
from typing import Any
import uuid

from core.fingerprint import stat_fingerprint
from core.fs_utils import GIT_ENV, run_git, validate_safe_id
from core.workspace import validate_git_ref, workspace_root

BUNDLED_HELPER = Path(__file__).resolve().parents[2] / "tools" / "git-helper.sh"
ALLOWED_COMMANDS = ("status", "fetch", "pull", "cleanup", "rebase", "gc", "all", "checkout")
GIT_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,119}$")
DEFAULT_JOB_TIMEOUT = 600  # 10 minutes for large multi-remote fetches
_JOBS: dict[str, dict[str, Any]] = {}
_JOB_QUEUE: list[str] = []
_JOBS_LOCK = threading.Lock()


def get_workspace_root(explicit_root: Path | None = None) -> Path:
    """Return the workspace root directory scanned for git repositories."""
    if explicit_root is not None:
        return explicit_root
    env_root = os.environ.get("GIT_HELPER_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser()
    return workspace_root()


def find_git_helper(explicit_path: Path | None = None) -> Path | None:
    """Locate git-helper.sh: the workspace's own, else the one that comes with this app."""
    candidates: list[Path] = []
    if explicit_path is not None:
        candidates.append(explicit_path)
    env_path = os.environ.get("GIT_HELPER_PATH", "").strip()
    if env_path:
        candidates.append(Path(env_path).expanduser())
    ws = get_workspace_root()
    candidates.extend([
        ws / "git-helper.sh",
        ws / "tools" / "git-helper.sh",
        BUNDLED_HELPER,
    ])
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def discover_repos(root: Path | None = None, depth: int = 2) -> list[Path]:
    """Discover git repositories under `root` up to `depth` levels (matching git-helper.sh)."""
    base = get_workspace_root(root)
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
            if entry.is_symlink() or not entry.is_dir():
                continue
            if entry.name in ("node_modules", ".git", "venv", ".venv", "__pycache__"):
                continue
            if (entry / ".git").exists():
                repos.append(entry)
                continue
            if level < max_depth:
                _walk(entry, level + 1)

    _walk(base, 1)
    return repos


def list_repo_statuses(root: Path | None = None, depth: int = 2) -> list[dict[str, Any]]:
    """Collect branch, dirty state, ahead/behind counts, stashes, and gone branches per repo."""
    items: list[dict[str, Any]] = []
    for repo in discover_repos(root=root, depth=depth):
        br_res = run_git(["branch", "--show-current"], cwd=repo, timeout=5)
        branch = br_res.stdout.strip() or "(detached)"

        st_res = run_git(["status", "--porcelain", "--untracked-files=no"], cwd=repo, timeout=5)
        dirty = bool(st_res.stdout.strip())

        ab_res = run_git(["rev-list", "--left-right", "--count", "@{u}...HEAD"], cwd=repo, timeout=5)
        has_upstream = ab_res.returncode == 0
        behind = 0
        ahead = 0
        if has_upstream:
            parts = ab_res.stdout.strip().split()
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                behind, ahead = int(parts[0]), int(parts[1])

        stash_res = run_git(["stash", "list"], cwd=repo, timeout=5)
        stashes = len([ln for ln in stash_res.stdout.splitlines() if ln.strip()]) if stash_res.returncode == 0 else 0

        gone_res = run_git(["for-each-ref", "--format=%(upstream:track)", "refs/heads"], cwd=repo, timeout=5)
        gone_count = (
            sum(1 for ln in gone_res.stdout.splitlines() if "[gone]" in ln)
            if gone_res.returncode == 0
            else 0
        )

        items.append({
            "name": repo.name,
            "path": str(repo),
            "branch": branch,
            "dirty": dirty,
            "has_upstream": has_upstream,
            "ahead": ahead,
            "behind": behind,
            "stashes": stashes,
            "gone_count": gone_count,
        })
    return items


def git_fingerprint(root: Path | None = None, depth: int = 2) -> str:
    """Compute a fast stat-only fingerprint of repo HEAD/index/refs/stash changes."""
    repos = discover_repos(root=root, depth=depth)
    targets = [
        repo / ".git" / rel
        for repo in repos
        for rel in ("HEAD", "index", "refs/heads", "refs/remotes", "refs/stash")
    ]
    return f"{len(repos)}:{stat_fingerprint(targets)}"


VERSION_REF_RE = re.compile(r"^(?:master|(?:saas-)?\d+\.\d+)$")


def _build_helper_args(
    command: str,
    repos: list[str] | None = None,
    dry_run: bool = False,
    assume_yes: bool = False,
    branch: str = "",
    version: str = "",
    create_odoo: bool = False,
    create_enterprise: bool = False,
    helper_path: Path | None = None,
) -> tuple[list[str], str]:
    if command not in ALLOWED_COMMANDS:
        raise ValueError(f"Unsupported command {command!r}. Must be one of {ALLOWED_COMMANDS}.")

    helper = find_git_helper(helper_path)
    if helper is None:
        raise FileNotFoundError("git-helper.sh not found in workspace.")

    args: list[str] = [str(helper)]
    if dry_run:
        args.append("-n")
    if assume_yes and command in ("cleanup", "all"):
        args.append("-y")

    for repo_name in repos or []:
        safe_repo = validate_safe_id(repo_name, "repo")
        args.extend(["-r", safe_repo])

    if command == "checkout":
        safe_branch = validate_git_ref(branch, "branch")
        if create_odoo:
            args.append("-o")
        if create_enterprise:
            args.append("-e")
        args.append("checkout")
        args.append(safe_branch)
        if version.strip():
            ver = version.strip()
            if not VERSION_REF_RE.match(ver):
                raise ValueError(f"Invalid version: {version!r}. Expected 'master', '19.0', or 'saas-19.4'.")
            args.append(ver)
    else:
        args.append(command)

    return args, " ".join(["git-helper.sh", *args[1:]])


def _serialize_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job["job_id"],
        "label": job["label"],
        "command": job["command"],
        "status": job["status"],
        "ok": job["ok"],
        "returncode": job["returncode"],
        "output": "\n".join(job["lines"]).strip()
        or ("Running..." if job["status"] == "running" else "(no output)"),
    }


def _launch_job_locked(job: dict[str, Any]) -> None:
    """Spawn a queued/new git-helper subprocess. Caller must hold _JOBS_LOCK."""
    proc = subprocess.Popen(
        job["args"],
        cwd=job["ws_root"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=job["env"],
        start_new_session=True,
    )
    job["proc"] = proc
    job["status"] = "running"
    timeout = job["timeout"]

    def _watch_timeout() -> None:
        if proc.poll() is not None:
            return
        with _JOBS_LOCK:
            job["lines"].append(f"\n[timeout] Command exceeded {timeout}s and was terminated.")
            job["status"] = "timeout"
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            pass

    timer = threading.Timer(timeout, _watch_timeout)
    timer.daemon = True
    timer.start()

    def _reader() -> None:
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    with _JOBS_LOCK:
                        job["lines"].append(line.rstrip("\r\n"))
            rc = proc.wait()
        finally:
            timer.cancel()
        with _JOBS_LOCK:
            if job["cancelled"]:
                job["status"] = "cancelled"
                job["ok"] = False
            elif job["status"] == "timeout":
                job["ok"] = False
            else:
                job["status"] = "done"
                job["ok"] = rc == 0
            job["returncode"] = rc
            job["proc"] = None
            _start_next_queued_locked()

    threading.Thread(target=_reader, daemon=True).start()


def _start_next_queued_locked() -> None:
    """Pop and start the next non-cancelled queued job. Caller must hold _JOBS_LOCK."""
    while _JOB_QUEUE:
        next_id = _JOB_QUEUE.pop(0)
        next_job = _JOBS.get(next_id)
        if next_job and next_job["status"] == "queued" and not next_job["cancelled"]:
            next_job["lines"] = []
            _launch_job_locked(next_job)
            return


def start_git_helper_job(
    command: str,
    repos: list[str] | None = None,
    dry_run: bool = False,
    assume_yes: bool = False,
    branch: str = "",
    version: str = "",
    create_odoo: bool = False,
    create_enterprise: bool = False,
    helper_path: Path | None = None,
    root: Path | None = None,
    timeout: int = DEFAULT_JOB_TIMEOUT,
) -> dict[str, Any]:
    """Start or queue an allowlisted git-helper.sh command and stream output."""
    args, display_cmd = _build_helper_args(
        command=command,
        repos=repos,
        dry_run=dry_run,
        assume_yes=assume_yes,
        branch=branch,
        version=version,
        create_odoo=create_odoo,
        create_enterprise=create_enterprise,
        helper_path=helper_path,
    )
    ws_root = get_workspace_root(root)
    env = dict(GIT_ENV)
    env["GIT_HELPER_ROOT"] = str(ws_root)

    job_id = uuid.uuid4().hex[:12]
    short_label = f"{command} {branch}".strip() if command == "checkout" and branch else command
    job: dict[str, Any] = {
        "job_id": job_id,
        "label": short_label,
        "command": display_cmd,
        "status": "queued",
        "ok": None,
        "returncode": None,
        "lines": [],
        "proc": None,
        "cancelled": False,
        "created_at": time.monotonic(),
        "args": args,
        "ws_root": str(ws_root),
        "env": env,
        "timeout": timeout,
    }
    with _JOBS_LOCK:
        # Keep only the most recent 25 jobs in memory
        if len(_JOBS) >= 25:
            for k in list(_JOBS.keys()):
                if _JOBS[k]["status"] not in ("running", "queued"):
                    _JOBS.pop(k, None)
                    break
        busy = any(j["status"] == "running" for j in _JOBS.values())
        _JOBS[job_id] = job
        if busy:
            job["lines"] = ["Queued — waiting for current git command to finish..."]
            _JOB_QUEUE.append(job_id)
        else:
            _launch_job_locked(job)

    return {"job_id": job_id, "label": short_label, "command": display_cmd, "status": job["status"]}


def list_git_helper_jobs() -> dict[str, Any]:
    """Return all tracked git-helper jobs (queued, running, and recent finished)."""
    with _JOBS_LOCK:
        jobs = [_serialize_job(j) for j in _JOBS.values()]
        has_active = any(j["status"] in ("running", "queued") for j in _JOBS.values())
    return {"jobs": jobs, "has_active": has_active}


def get_git_helper_job(job_id: str) -> dict[str, Any] | None:
    """Return the current status and streamed output of a background git-helper job."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return None
        return _serialize_job(job)


def cancel_git_helper_job(job_id: str) -> dict[str, Any] | None:
    """Cancel a queued job before execution or terminate a running job cleanly."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return None
        job["cancelled"] = True
        if job["status"] == "queued":
            job["status"] = "cancelled"
            job["ok"] = False
            job["lines"].append("[cancelled] Cancelled before execution.")
            if job_id in _JOB_QUEUE:
                _JOB_QUEUE.remove(job_id)
            return _serialize_job(job)
        proc = job.get("proc")
    if proc is not None and proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            pass
    return get_git_helper_job(job_id)


def delete_git_helper_job(job_id: str) -> bool:
    """Dismiss a finished/cancelled git-helper job from the in-memory list."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return False
        if job["status"] in ("running", "queued"):
            raise ValueError("Cannot dismiss an active or queued job; cancel it first.")
        _JOBS.pop(job_id, None)
        return True


def shutdown_git_jobs(grace: float = 1.5) -> None:
    """Terminate any running git-helper subprocesses on server shutdown."""
    with _JOBS_LOCK:
        _JOB_QUEUE.clear()
        running = [j for j in _JOBS.values() if j.get("proc") is not None]
    for job in running:
        proc = job.get("proc")
        if proc is None or proc.poll() is not None:
            continue
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            continue
    deadline = time.monotonic() + grace
    for job in running:
        proc = job.get("proc")
        if proc is None or proc.poll() is not None:
            continue
        rem = max(0.05, deadline - time.monotonic())
        try:
            proc.wait(timeout=rem)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                pass
