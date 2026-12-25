"""Review module: FastAPI router and ModuleManifest."""

from __future__ import annotations

from pathlib import Path
import shlex
from typing import Any

from fastapi import APIRouter

from core.errors import BadRequest, NotFound
from core.findings import Finding, needs_repos
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, NavTab
from modules.review.service import count_reviews, get_review, hooks_installed, list_reviews, reviews_fingerprint, save_review_state

APP_DIR = Path(__file__).resolve().parents[2]


def build_router(root: Path | None = None) -> APIRouter:
    router = APIRouter()

    @router.get("/api/reviews")
    def get_reviews() -> dict[str, Any]:
        return {
            **list_reviews(root),
            "hooks_installed": hooks_installed(root),
            "install_command": shlex.join([str(APP_DIR / "run.sh"), "review-hooks", "install"]),
        }

    @router.get("/api/reviews/{review_id}")
    def get_one_review(review_id: str) -> dict[str, Any]:
        try:
            return get_review(review_id, root)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except FileNotFoundError as exc:
            raise NotFound(str(exc)) from exc

    @router.patch("/api/reviews/{review_id}/state")
    def patch_review_state(review_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return {"state": save_review_state(review_id, payload, root)}
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except FileNotFoundError as exc:
            raise NotFound(str(exc)) from exc

    return router


def _build(ctx: ModuleContext) -> ModuleRuntime:
    root = ctx.kwargs.get("workspace_root") or ctx.workspace_root
    return ModuleRuntime(
        router=build_router(root),
        fingerprint=lambda: reviews_fingerprint(root),
        badge_counts=lambda: {"review": min(100, count_reviews(root))},
    )


def _missing(found: Finding) -> str:
    return needs_repos(found) or ("" if "Claude" in found.assistants else "Claude Code was not found.")


MODULE = ModuleManifest(
    id="review",
    title="Review",
    about="What a Claude answer changed, to read and comment",
    missing=_missing,
    app_id="git",
    app_title="Git",
    app_order=20,
    static_dir=Path(__file__).resolve().parent / "static",
    nav_tabs=(NavTab(id="review", label="Review"),),
    css=("review.css",),
    build=_build,
    order=45,
)
