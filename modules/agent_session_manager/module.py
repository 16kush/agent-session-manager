"""Agent Session Manager module: FastAPI router and ModuleManifest."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from core.fingerprint import ttl_cache
from core.fs_utils import run_git
from core.findings import needs_assistant
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, NavTab
from core.providers import get_shared_providers
from modules.agent_session_manager.models import (
    BulkCompactRequest,
    BulkDeleteRequest,
    CompactResult,
    DeleteResult,
    ProviderName,
    SessionDetail,
    SessionSummary,
    UpdateSessionRequest,
)
from modules.agent_session_manager.providers.agy import AgyProvider
from modules.agent_session_manager.providers.base import ProviderAdapter
from modules.agent_session_manager.providers.claude import ClaudeProvider
from modules.agent_session_manager.providers.gemini import GeminiProvider
from modules.agent_session_manager.services.meta import (
    DEFAULT_META_PATH,
    apply_session_meta,
    apply_sessions_meta,
    update_session_meta,
)
from modules.agent_session_manager.services.plans import linked_plans_for_session, list_plans, read_plan
from modules.agent_session_manager.services.skills import list_skills
from modules.agent_session_manager.services.trash import (
    DEFAULT_TRASH_DIR,
    list_trash,
    purge_trash,
    restore_from_trash,
    validate_safe_id,
)

logger = logging.getLogger("agent_session_manager")
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    logger.addHandler(_h)
    logger.setLevel(logging.INFO)


def _ts_epoch(ts: str) -> float:
    if not ts:
        return 0.0
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def build_router(
    providers: dict[ProviderName, ProviderAdapter] | None = None,
    trash_dir: Path | None = None,
    meta_path: Path | None = None,
    skill_dirs: dict[str, list[Path]] | None = None,
    plan_roots: dict[str, Path] | None = None,
) -> APIRouter:
    """Build the FastAPI APIRouter for the Agent Session Manager module."""
    router = APIRouter()
    effective_trash = trash_dir or DEFAULT_TRASH_DIR
    effective_meta = meta_path or DEFAULT_META_PATH

    if providers is not None:
        registry: dict[ProviderName, ProviderAdapter] = providers
    elif trash_dir is None:
        shared = get_shared_providers()
        registry = {"claude": shared[0], "gemini": shared[1], "agy": shared[2]}
    else:
        registry = {
            "claude": ClaudeProvider(trash_dir=effective_trash),
            "gemini": GeminiProvider(trash_dir=effective_trash),
            "agy": AgyProvider(trash_dir=effective_trash),
        }

    @router.get("/api/sessions")
    def list_sessions(
        provider: ProviderName | None = Query(default=None),
        project: str | None = Query(default=None),
        q: str | None = Query(default=None),
        include_archived: bool = Query(default=False),
        include_temp: bool = Query(default=False),
        full_text: bool = Query(default=False),
        sort_by: str = Query(
            default="updated_at",
            pattern="^(updated_at|size_bytes|provider|title|project|status|message_count)$",
        ),
        sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    ) -> dict[str, Any]:
        all_sessions: list[SessionSummary] = []
        for adapter in registry.values():
            all_sessions.extend(adapter.list_sessions(include_archived=include_archived, include_temp=include_temp))

        if not include_temp:
            all_sessions = [
                s for s in all_sessions if not s.project_path.startswith("/tmp/") and (s.message_count is None or s.message_count > 0)
            ]
        apply_sessions_meta(all_sessions, effective_meta)

        by_provider: dict[str, dict[str, int]] = {}
        for s in all_sessions:
            bucket = by_provider.setdefault(s.provider, {"count": 0, "size_bytes": 0})
            bucket["count"] += 1
            bucket["size_bytes"] += s.size_bytes

        all_projects = sorted({s.project for s in all_sessions if s.project})
        sessions = [s for s in all_sessions if not provider or s.provider == provider]

        if project:
            sessions = [s for s in sessions if s.project == project or s.project_path == project]
        if q:
            needle = q.lower()
            sessions = [
                s
                for s in sessions
                if needle in s.title.lower()
                or needle in s.project.lower()
                or needle in s.id.lower()
                or (full_text and registry[s.provider].matches_text(s.id, q))
            ]

        if sort_by == "updated_at" and sort_dir == "desc":
            sessions.sort(
                key=lambda s: (
                    1 if s.pinned else 0,
                    1 if s.status == "active" else 0,
                    _ts_epoch(s.updated_at),
                    s.title.lower(),
                ),
                reverse=True,
            )
        else:
            sort_keys = {
                "updated_at": lambda s: (_ts_epoch(s.updated_at), s.title.lower()),
                "size_bytes": lambda s: (s.size_bytes, s.title.lower()),
                "message_count": lambda s: (s.message_count if s.message_count is not None else -1, s.title.lower()),
                "provider": lambda s: (s.provider, s.title.lower()),
                "title": lambda s: s.title.lower(),
                "project": lambda s: (s.project.lower(), s.title.lower()),
                "status": lambda s: (s.status, s.title.lower()),
            }
            sessions.sort(key=sort_keys[sort_by], reverse=(sort_dir == "desc"))

        return {
            "sessions": [s.model_dump() for s in sessions],
            "projects": all_projects,
            "stats": {
                "total_count": len(all_sessions),
                "total_bytes": sum(s.size_bytes for s in all_sessions),
                "by_provider": by_provider,
                "skills_count": len(list_skills(skill_dirs=skill_dirs)),
            },
        }

    @router.get("/api/sessions/{provider}/{session_id}", response_model=SessionDetail)
    def get_session(provider: ProviderName, session_id: str) -> SessionDetail:
        try:
            validate_safe_id(session_id, "session_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        detail = registry[provider].get_session(session_id)
        if not detail:
            raise HTTPException(status_code=404, detail="Session not found")
        apply_session_meta(detail, effective_meta)
        if detail.project_path and Path(detail.project_path).is_dir():
            branch_proc = run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=Path(detail.project_path), timeout=5)
            if branch_proc.returncode == 0 and branch_proc.stdout.strip():
                detail.extra["git_branch"] = branch_proc.stdout.strip()
        claude_base = getattr(registry.get("claude"), "base_dir", None)
        detail.extra["plans"] = linked_plans_for_session(provider, session_id, plan_roots=plan_roots, claude_base=claude_base)
        return detail

    @router.get("/api/sessions/{provider}/{session_id}/export")
    def export_session(
        provider: ProviderName,
        session_id: str,
        format: Literal["md", "json"] = Query(default="md"),
    ) -> Response:
        try:
            validate_safe_id(session_id, "session_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        detail = registry[provider].get_session(session_id)
        if not detail:
            raise HTTPException(status_code=404, detail="Session not found")
        apply_session_meta(detail, effective_meta)
        safe_stem = re.sub(r"[^A-Za-z0-9_.-]", "_", detail.id[:8])
        if format == "json":
            filename = f"{detail.provider}-{safe_stem}.json"
            return JSONResponse(
                detail.model_dump(),
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                    "X-Content-Type-Options": "nosniff",
                },
            )
        lines = [
            f"# {detail.title}",
            "",
            f"- **Provider:** `{detail.provider}`",
            f"- **Session ID:** `{detail.id}`",
            f"- **Project:** `{detail.project_path or detail.project}`",
            f"- **Updated:** `{detail.updated_at}`",
            f"- **Resume:** `{detail.resume_command}`",
            "",
            "---",
            "",
        ]
        for msg in detail.messages:
            lines.append(f"## {msg.role.capitalize()}")
            if msg.timestamp:
                lines.append(f"*{msg.timestamp}*")
            lines.extend(["", msg.text, ""])
        filename = f"{detail.provider}-{safe_stem}.md"
        return PlainTextResponse(
            "\n".join(lines),
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/api/trash")
    def get_trash() -> dict[str, Any]:
        items = list_trash(effective_trash)
        return {"items": items, "total_count": len(items), "total_bytes": sum(int(i["size_bytes"]) for i in items)}

    @router.post("/api/trash/{trash_id}/restore")
    def restore_trash_item(trash_id: str) -> dict[str, Any]:
        roots = [p.base_dir for p in registry.values()]
        try:
            res = restore_from_trash(trash_id, effective_trash, allowed_roots=roots)
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not res:
            raise HTTPException(status_code=404, detail="Trash item not found")
        return res

    def _forget_purged(items: list[dict[str, Any]]) -> None:
        for item in items:
            adapter = registry.get(str(item.get("provider") or ""))
            session_id = str(item.get("session_id") or "")
            if adapter is not None and session_id:
                adapter.forget_session(session_id)

    @router.delete("/api/trash/{trash_id}")
    def delete_trash_item(trash_id: str) -> dict[str, Any]:
        purged = [i for i in list_trash(effective_trash) if i["trash_id"] == trash_id]
        try:
            freed = purge_trash(trash_id, effective_trash)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _forget_purged(purged)
        return {"deleted": True, "freed_bytes": freed}

    @router.delete("/api/trash")
    def empty_all_trash() -> dict[str, Any]:
        purged = list_trash(effective_trash)
        freed = purge_trash(None, effective_trash)
        _forget_purged(purged)
        return {"emptied": True, "freed_bytes": freed}

    @router.get("/api/plans")
    def get_plans(
        provider: ProviderName | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> dict[str, Any]:
        claude_base = getattr(registry.get("claude"), "base_dir", None)
        items = list_plans(plan_roots=plan_roots, claude_base=claude_base, provider=provider, query=q)
        return {"plans": items, "total_count": len(items)}

    @router.get("/api/plans/{provider}/{scope}/{filename}")
    def get_plan_detail(provider: ProviderName, scope: str, filename: str) -> dict[str, Any]:
        try:
            plan = read_plan(provider, scope, filename, plan_roots=plan_roots)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        return plan

    @router.get("/api/skills")
    def get_skills(
        provider: ProviderName | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> dict[str, Any]:
        items = list_skills(skill_dirs=skill_dirs, query=q)
        if provider:
            items = [s for s in items if provider in s["providers"]]
        return {"skills": items, "total_count": len(items)}

    @router.get("/api/live")
    def get_live_agents() -> dict[str, Any]:
        live: list[dict[str, Any]] = []
        for adapter in registry.values():
            for s in adapter.list_sessions(include_archived=False):
                if (
                    s.status != "active"
                    or s.project_path.startswith("/tmp/")
                    or (s.message_count is not None and s.message_count <= 0)
                ):
                    continue
                detail = adapter.get_session(s.id)
                last_step = ""
                recent_steps: list[dict[str, Any]] = []
                if detail:
                    if detail.timeline:
                        recent_steps = [t.model_dump() for t in detail.timeline[-5:]]
                        last_t = detail.timeline[-1]
                        last_step = f"[{last_t.name}] {last_t.detail}".strip()
                    elif detail.messages:
                        last_m = detail.messages[-1]
                        last_step = f"[{last_m.role}] {last_m.text[:140]}"
                live.append({**s.model_dump(), "last_activity": last_step, "recent_steps": recent_steps})
        live.sort(key=lambda item: _ts_epoch(item.get("updated_at", "")), reverse=True)
        return {"agents": live, "total_count": len(live)}

    @router.delete("/api/sessions/{provider}/{session_id}", response_model=DeleteResult)
    def delete_session(
        provider: ProviderName,
        session_id: str,
        permanent: bool = Query(default=False),
    ) -> DeleteResult:
        try:
            validate_safe_id(session_id, "session_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        res = registry[provider].delete_session(session_id, permanent=permanent)
        if not res.deleted:
            logger.warning("Delete blocked [%s/%s]: %s", provider, session_id[:8], res.message)
            raise HTTPException(status_code=409, detail=res.message)
        logger.warning("Deleted [%s/%s] mode=%s freed=%dB", provider, session_id[:8], res.mode, res.freed_bytes)
        return res

    @router.post("/api/sessions/{provider}/{session_id}/compact", response_model=CompactResult)
    def compact_session(provider: ProviderName, session_id: str) -> CompactResult:
        try:
            validate_safe_id(session_id, "session_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        res = registry[provider].compact_session(session_id)
        if not res.compacted:
            logger.warning("Compact blocked [%s/%s]: %s", provider, session_id[:8], res.message)
            raise HTTPException(status_code=409, detail=res.message)
        logger.warning("Compacted [%s/%s] saved=%dB", provider, session_id[:8], res.saved_bytes)
        return res

    def _validate_bulk_items(items: list[Any]) -> None:
        """Check every item first so a bad one cannot leave the batch half done."""
        for item in items:
            if item.provider not in registry:
                raise HTTPException(status_code=400, detail=f"Unknown provider: {item.provider}")
            try:
                validate_safe_id(item.id, "session_id")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/sessions/bulk-delete")
    def bulk_delete(req: BulkDeleteRequest) -> dict[str, Any]:
        results: list[DeleteResult] = []
        freed_total = 0
        _validate_bulk_items(req.items)
        for item in req.items:
            res = registry[item.provider].delete_session(item.id, permanent=req.permanent)
            results.append(res)
            if res.deleted:
                freed_total += res.freed_bytes
        deleted_n = sum(1 for r in results if r.deleted)
        logger.warning("Bulk delete count=%d/%d permanent=%s freed=%dB", deleted_n, len(results), req.permanent, freed_total)
        return {
            "results": [r.model_dump() for r in results],
            "deleted_count": deleted_n,
            "failed_count": sum(1 for r in results if not r.deleted),
            "freed_bytes": freed_total,
        }

    @router.post("/api/sessions/bulk-compact")
    def bulk_compact(req: BulkCompactRequest) -> dict[str, Any]:
        results: list[CompactResult] = []
        saved_total = 0
        _validate_bulk_items(req.items)
        for item in req.items:
            res = registry[item.provider].compact_session(item.id)
            results.append(res)
            if res.compacted:
                saved_total += res.saved_bytes
        compacted_n = sum(1 for r in results if r.compacted)
        logger.warning("Bulk compact count=%d/%d saved=%dB", compacted_n, len(results), saved_total)
        return {
            "results": [r.model_dump() for r in results],
            "compacted_count": compacted_n,
            "failed_count": sum(1 for r in results if not r.compacted),
            "saved_bytes": saved_total,
        }

    @router.patch("/api/sessions/{provider}/{session_id}", response_model=SessionSummary)
    def update_session(
        provider: ProviderName,
        session_id: str,
        req: UpdateSessionRequest,
    ) -> SessionSummary:
        try:
            validate_safe_id(session_id, "session_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        updated: SessionSummary | None = None
        if req.archived is not None:
            try:
                updated = registry[provider].update_session(session_id, req)
            except NotImplementedError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except RuntimeError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        elif req.title is not None or req.pinned is not None:
            try:
                updated = registry[provider].update_session(session_id, req)
            except (NotImplementedError, RuntimeError):
                updated = registry[provider].get_summary(session_id)
        else:
            updated = registry[provider].get_summary(session_id)

        if not updated:
            raise HTTPException(status_code=404, detail="Session not found")

        if req.pinned is not None or req.tags is not None or req.title is not None:
            update_session_meta(
                provider,
                session_id,
                pinned=req.pinned,
                tags=req.tags,
                title=req.title,
                meta_path=effective_meta,
            )
        return apply_session_meta(updated, effective_meta)

    return router


def session_fingerprint() -> str:
    """Compute a fast mtime+count fingerprint across CLI session, plan, trash, and meta dirs."""
    home = Path.home()
    roots = [
        home / ".claude" / "projects",
        home / ".claude" / "plans",
        home / ".gemini" / "tmp",
        home / ".gemini" / "antigravity-cli" / "conversations",
        home / ".gemini" / "antigravity-cli" / "brain",
        DEFAULT_TRASH_DIR,
    ]
    count = 0
    max_ns = 0
    sum_ns = 0
    for root in roots:
        if not root.is_dir():
            continue
        try:
            st_r = root.stat()
            max_ns = max(max_ns, st_r.st_mtime_ns)
            with os.scandir(root) as it:
                for entry in it:
                    count += 1
                    try:
                        st = entry.stat(follow_symlinks=False)
                        max_ns = max(max_ns, st.st_mtime_ns)
                        sum_ns += st.st_mtime_ns
                        if entry.is_dir(follow_symlinks=False):
                            with os.scandir(entry.path) as sub:
                                for child in sub:
                                    count += 1
                                    try:
                                        cst = child.stat(follow_symlinks=False)
                                        max_ns = max(max_ns, cst.st_mtime_ns)
                                        sum_ns += cst.st_mtime_ns
                                    except OSError:
                                        pass
                    except OSError:
                        pass
        except OSError:
            pass
    if DEFAULT_META_PATH.is_file():
        try:
            sum_ns += DEFAULT_META_PATH.stat().st_mtime_ns
        except OSError:
            pass
    return f"{count}:{max_ns}:{sum_ns}"


@ttl_cache(5.0)
def session_badge_counts() -> dict[str, int]:
    """Return lightweight badge counts for Sessions, Live, Skills, and Plans."""
    adapters = get_shared_providers()
    sessions = []
    for ad in adapters:
        try:
            sessions.extend(ad.list_sessions(include_archived=False, include_temp=False))
        except Exception:
            pass
    live_count = sum(1 for s in sessions if s.status == "active" and (s.message_count is None or s.message_count > 0))
    try:
        skills_count = len(list_skills())
    except Exception:
        skills_count = 0
    try:
        plans_count = len(list_plans())
    except Exception:
        plans_count = 0
    return {
        "sessions": len(sessions),
        "live": live_count,
        "skills": skills_count,
        "plans": plans_count,
    }


def _build(ctx: ModuleContext) -> ModuleRuntime:
    return ModuleRuntime(
        router=build_router(**ctx.kwargs),
        fingerprint=session_fingerprint,
        badge_counts=session_badge_counts,
    )


MODULE = ModuleManifest(
    id="agent_session_manager",
    title="Agent Sessions",
    about="Search, resume and export your AI chats",
    missing=needs_assistant,
    app_id="sessions",
    app_title="Sessions",
    app_order=10,
    static_dir=Path(__file__).parent / "static",
    nav_tabs=(
        NavTab(id="sessions", label="Sessions", shortcut="1"),
        NavTab(id="live", label="Live", shortcut="2", has_live_dot=True),
        NavTab(id="skills", label="Skills", shortcut="3"),
        NavTab(id="plans", label="Plans", shortcut="4"),
    ),
    build=_build,
    order=10,
)
