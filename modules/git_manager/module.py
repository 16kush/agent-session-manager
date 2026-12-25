"""Git Manager module: FastAPI router and ModuleManifest."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from core.errors import BadRequest, NotFound
from core.fs_utils import validate_safe_id
from core.findings import needs_repos
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, NavTab
from modules.git_manager.service import (
    cancel_git_helper_job,
    delete_git_helper_job,
    find_git_helper,
    get_git_helper_job,
    git_fingerprint,
    list_git_helper_jobs,
    list_repo_statuses,
    shutdown_git_jobs,
    start_git_helper_job,
)


def _safe_job_id(job_id: str) -> str:
    try:
        return validate_safe_id(job_id, "job_id")
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc


def build_router(
    git_root: Path | None = None,
    git_helper_path: Path | None = None,
) -> APIRouter:
    """Build the FastAPI APIRouter for the Workspace Git Manager module."""
    router = APIRouter()

    @router.get("/api/git/repos")
    def get_git_repos() -> dict[str, Any]:
        repos = list_repo_statuses(root=git_root)
        helper = find_git_helper(git_helper_path)
        return {"repos": repos, "total_count": len(repos), "helper_available": helper is not None}

    @router.post("/api/git/run")
    def run_git_helper_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        command = str(payload.get("command") or "").strip()
        repos = [str(r) for r in (payload.get("repos") or []) if str(r).strip()]
        try:
            return start_git_helper_job(
                command=command,
                repos=repos,
                dry_run=bool(payload.get("dry_run", False)),
                assume_yes=bool(payload.get("assume_yes", False)),
                branch=str(payload.get("branch") or ""),
                version=str(payload.get("version") or ""),
                create_odoo=bool(payload.get("create_odoo", False)),
                create_enterprise=bool(payload.get("create_enterprise", False)),
                helper_path=git_helper_path,
                root=git_root,
            )
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except FileNotFoundError as exc:
            raise NotFound(str(exc)) from exc

    @router.get("/api/git/jobs")
    def list_git_jobs_endpoint() -> dict[str, Any]:
        return list_git_helper_jobs()

    @router.get("/api/git/jobs/{job_id}")
    def get_git_job_endpoint(job_id: str) -> dict[str, Any]:
        job = get_git_helper_job(_safe_job_id(job_id))
        if not job:
            raise NotFound("Job not found")
        return job

    @router.post("/api/git/jobs/{job_id}/cancel")
    def cancel_git_job_endpoint(job_id: str) -> dict[str, Any]:
        job = cancel_git_helper_job(_safe_job_id(job_id))
        if not job:
            raise NotFound("Job not found")
        return job

    @router.delete("/api/git/jobs/{job_id}")
    def delete_git_job_endpoint(job_id: str) -> dict[str, Any]:
        jid = _safe_job_id(job_id)
        try:
            removed = delete_git_helper_job(jid)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        if not removed:
            raise NotFound("Job not found")
        return {"deleted": True, "job_id": jid}

    return router


def _build(ctx: ModuleContext) -> ModuleRuntime:
    root = ctx.kwargs.get("git_root")
    helper = ctx.kwargs.get("git_helper_path")
    return ModuleRuntime(
        router=build_router(git_root=root, git_helper_path=helper),
        fingerprint=lambda: git_fingerprint(root=root),
        badge_counts=lambda: {"git": len(list_repo_statuses(root=root))},
        on_shutdown=shutdown_git_jobs,
    )


MODULE = ModuleManifest(
    id="git_manager",
    title="Git Manager",
    about="Branch and changes of all your repositories, fetch and pull",
    missing=needs_repos,
    app_id="git",
    app_title="Git",
    app_order=20,
    static_dir=Path(__file__).parent / "static",
    nav_tabs=(NavTab(id="git", label="Repositories", shortcut="5"),),
    build=_build,
    order=20,
)
