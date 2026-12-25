"""Prompt & Command Snippets module: FastAPI router and ModuleManifest."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from core.errors import BadRequest, Conflict, NotFound
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, NavTab
from modules.snippets.service import (
    SnippetStoreCorrupt,
    create_snippet,
    delete_snippet,
    list_snippets,
    snippets_fingerprint,
    update_snippet,
)


def _tags_from(payload: dict[str, Any]) -> list[str]:
    tags = payload.get("tags")
    return [str(t) for t in tags] if isinstance(tags, list) else []


def build_router(snippets_file: Path | None = None) -> APIRouter:
    """Build the FastAPI APIRouter for the Snippets module."""
    router = APIRouter()

    @router.get("/api/snippets")
    def get_snippets(category: str = "all", q: str = "") -> dict[str, Any]:
        try:
            items = list_snippets(category=category, query=q, path=snippets_file)
        except SnippetStoreCorrupt as exc:
            raise Conflict(str(exc)) from exc
        return {"snippets": items, "total_count": len(items)}

    @router.post("/api/snippets")
    def post_snippet(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return create_snippet(
                title=str(payload.get("title") or ""),
                body=str(payload.get("body") or ""),
                category=str(payload.get("category") or "shell"),
                tags=_tags_from(payload),
                path=snippets_file,
            )
        except SnippetStoreCorrupt as exc:
            raise Conflict(str(exc)) from exc
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc

    @router.put("/api/snippets/{snippet_id}")
    def put_snippet(snippet_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return update_snippet(
                snippet_id=snippet_id,
                title=str(payload.get("title") or ""),
                body=str(payload.get("body") or ""),
                category=str(payload.get("category") or "shell"),
                tags=_tags_from(payload),
                path=snippets_file,
            )
        except SnippetStoreCorrupt as exc:
            raise Conflict(str(exc)) from exc
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except FileNotFoundError as exc:
            raise NotFound(str(exc)) from exc

    @router.delete("/api/snippets/{snippet_id}")
    def del_snippet(snippet_id: str) -> dict[str, Any]:
        try:
            return delete_snippet(snippet_id, path=snippets_file)
        except SnippetStoreCorrupt as exc:
            raise Conflict(str(exc)) from exc
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except FileNotFoundError as exc:
            raise NotFound(str(exc)) from exc

    return router


def _build(ctx: ModuleContext) -> ModuleRuntime:
    sf = ctx.kwargs.get("snippets_file")
    return ModuleRuntime(
        router=build_router(snippets_file=sf),
        fingerprint=lambda: snippets_fingerprint(path=sf),
        badge_counts=lambda: {"snippets": len(list_snippets(path=sf))},
    )


MODULE = ModuleManifest(
    id="snippets",
    title="Snippets",
    about="Commands and prompts you use again",
    app_id="snippets",
    app_title="Snippets",
    app_order=50,
    static_dir=Path(__file__).resolve().parent / "static",
    nav_tabs=(NavTab(id="snippets", label="Snippets", shortcut="9"),),
    build=_build,
    order=60,
)
