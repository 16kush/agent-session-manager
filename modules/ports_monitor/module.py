"""Ports Monitor module: FastAPI router and ModuleManifest."""

from __future__ import annotations

from pathlib import Path
import shutil
import sys
from typing import Any

from fastapi import APIRouter

from core.errors import BadRequest, Forbidden, NotFound
from core.findings import Finding
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, NavTab
from modules.ports_monitor.service import kill_port_pid, list_ports, ports_fingerprint


def build_router() -> APIRouter:
    """Build the FastAPI APIRouter for the Ports Monitor module."""
    router = APIRouter()

    @router.get("/api/ports")
    def get_ports(category: str = "all", q: str = "") -> dict[str, Any]:
        items = list_ports(category=category, query=q)
        return {"ports": items, "total_count": len(items)}

    @router.post("/api/ports/kill")
    def post_kill_port(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            pid = int(payload.get("pid"))
        except (TypeError, ValueError) as exc:
            raise BadRequest("Invalid PID") from exc
        try:
            return kill_port_pid(pid, force=bool(payload.get("force", False)))
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        except PermissionError as exc:
            raise Forbidden(str(exc)) from exc
        except ProcessLookupError as exc:
            raise NotFound(str(exc)) from exc

    return router


def _build(_ctx: ModuleContext) -> ModuleRuntime:
    return ModuleRuntime(
        router=build_router(),
        fingerprint=ports_fingerprint,
        badge_counts=lambda: {"ports": len(list_ports())},
    )


def _missing(_found: Finding) -> str:
    if sys.platform != "linux":
        return "Works on Linux only."
    return "" if shutil.which("ss") else "Needs the ss command: install the package iproute2."


MODULE = ModuleManifest(
    id="ports_monitor",
    title="Ports",
    about="What listens on which port",
    missing=_missing,
    app_id="system",
    app_title="System",
    app_order=30,
    static_dir=Path(__file__).resolve().parent / "static",
    nav_tabs=(NavTab(id="ports", label="Ports", shortcut="6"),),
    build=_build,
    order=30,
)
