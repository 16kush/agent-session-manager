"""AI Usage module: FastAPI router and ModuleManifest."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, PlainTextResponse

from core.errors import BadRequest
from core.fingerprint import ttl_cache
from core.findings import needs_assistant
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, NavTab
from modules.agent_session_manager.providers.base import ProviderAdapter
from modules.ai_usage.service import compute_usage, export_usage_csv, usage_fingerprint


@ttl_cache(5.0)
def _usage_badge() -> dict[str, int]:
    return {"usage": compute_usage(days=30)["totals"]["sessions"]}


def build_router(providers: list[ProviderAdapter] | None = None) -> APIRouter:
    """Build the FastAPI APIRouter for the AI Usage module."""
    router = APIRouter()

    @router.get("/api/usage")
    def get_usage(days: int = Query(default=30, ge=0, le=3650)) -> dict[str, Any]:
        return compute_usage(days=days, providers=providers)

    @router.get("/api/usage/export")
    def get_usage_export(
        days: int = Query(default=30, ge=0, le=3650),
        format: str = Query(default="json"),
    ):
        summary = compute_usage(days=days, providers=providers)
        fmt = format.strip().lower()
        if fmt == "csv":
            return PlainTextResponse(
                export_usage_csv(summary),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="ai-usage.csv"'},
            )
        if fmt == "json":
            return JSONResponse(
                summary,
                headers={"Content-Disposition": 'attachment; filename="ai-usage.json"'},
            )
        raise BadRequest("Unsupported format (use json or csv)")

    return router


def _build(ctx: ModuleContext) -> ModuleRuntime:
    providers = ctx.kwargs.get("providers")
    return ModuleRuntime(
        router=build_router(providers=providers),
        fingerprint=usage_fingerprint,
        badge_counts=_usage_badge,
    )


MODULE = ModuleManifest(
    id="ai_usage",
    title="Usage",
    about="Sessions, messages and tokens per tool",
    missing=needs_assistant,
    app_id="usage",
    app_title="Usage",
    app_order=40,
    static_dir=Path(__file__).resolve().parent / "static",
    nav_tabs=(NavTab(id="usage", label="Usage", shortcut="8"),),
    build=_build,
    order=50,
)
