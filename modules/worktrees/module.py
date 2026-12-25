"""Git Worktrees module: FastAPI router and ModuleManifest."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from core.errors import BadRequest, Conflict, NotFound
from core.findings import needs_repos
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, NavTab
from modules.worktrees.service import (
    add_worktree,
    list_worktrees,
    prune_worktrees,
    remove_worktree,
    worktrees_fingerprint,
)


def _call(fn: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    except FileNotFoundError as exc:
        raise NotFound(str(exc)) from exc
    except RuntimeError as exc:
        raise Conflict(str(exc)) from exc


def build_router(workspace_root: Path | None = None) -> APIRouter:
    """Build the FastAPI APIRouter for the Git Worktrees module."""
    router = APIRouter()

    @router.get("/api/worktrees")
    def get_worktrees() -> dict[str, Any]:
        return list_worktrees(root=workspace_root)

    @router.post("/api/worktrees/add")
    def post_add_worktree(payload: dict[str, Any]) -> dict[str, Any]:
        return _call(
            add_worktree,
            repo_name=str(payload.get("repo") or ""),
            branch=str(payload.get("branch") or ""),
            target_path=str(payload.get("path") or ""),
            create_branch=bool(payload.get("create_branch", False)),
            base_ref=str(payload.get("base_ref") or ""),
            root=workspace_root,
        )

    @router.post("/api/worktrees/remove")
    def post_remove_worktree(payload: dict[str, Any]) -> dict[str, Any]:
        return _call(
            remove_worktree,
            repo_name=str(payload.get("repo") or ""),
            wt_path=str(payload.get("path") or ""),
            force=bool(payload.get("force", False)),
            root=workspace_root,
        )

    @router.post("/api/worktrees/prune")
    def post_prune_worktrees(payload: dict[str, Any]) -> dict[str, Any]:
        return _call(prune_worktrees, repo_name=str(payload.get("repo") or ""), root=workspace_root)

    return router


def _build(ctx: ModuleContext) -> ModuleRuntime:
    root = ctx.kwargs.get("workspace_root") or ctx.workspace_root
    return ModuleRuntime(
        router=build_router(workspace_root=root),
        fingerprint=lambda: worktrees_fingerprint(root=root),
        badge_counts=lambda: {"worktrees": len(list_worktrees(root=root).get("worktrees", []))},
    )


MODULE = ModuleManifest(
    id="worktrees",
    title="Worktrees",
    about="Git worktrees of your repositories",
    missing=needs_repos,
    app_id="git",
    app_title="Git",
    app_order=20,
    static_dir=Path(__file__).resolve().parent / "static",
    nav_tabs=(NavTab(id="worktrees", label="Worktrees", shortcut="7"),),
    build=_build,
    order=40,
)
