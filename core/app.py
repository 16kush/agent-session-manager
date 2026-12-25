"""Agent Session Manager FastAPI core shell: security middleware and modular plugin loader."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import threading
import time
from typing import Any, Callable
from urllib.parse import urlparse
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from core.errors import register_error_handlers
from core.findings import look_around
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, discover_modules, sort_by_depends
from core.settings import APP_TITLE, config_dir, migrate_old_config, owner_name
from core.setup import build_router as build_setup_router, setup_needed
from core.telemetry import TelemetryBus
from core.workspace import workspace_root

CORE_STATIC_DIR = Path(__file__).parent / "static"
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver"}
ALLOWED_CSRF_HEADERS = {"agent-ctl", "kush-ui"}  # "kush-ui": pages still open from before the rename
MUTATING_METHODS = {"POST", "DELETE", "PATCH", "PUT"}
CSP_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)

STATIC_PREFIXES = ("/static/", "/core/static/", "/modules/")


class VersionedAssets:
    """Serve static files under /v/<version>/ as well, the version changing on every start.

    ES modules are imported by URL, so a browser that cached a module before an update keeps
    using it, however it was told to revalidate later. New URLs on each start avoid that: the
    page, the module entries and the CSS carry the prefix, and relative imports inherit it.
    Any version is accepted, so a tab still open on an older run gets current files.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        path = scope.get("path", "")
        if scope["type"] == "http" and path.startswith("/v/"):
            rest = "/" + path[3:].partition("/")[2]
            if rest.startswith(STATIC_PREFIXES):
                scope = {**scope, "path": rest, "raw_path": rest.encode()}
        await self.app(scope, receive, send)


def create_app(
    enabled_modules: set[str] | None = None,
    module_kwargs: dict[str, dict[str, Any]] | None = None,
    modules: list[ModuleManifest] | None = None,
    home: Path | None = None,
    reload: Callable[[], None] | None = None,
) -> FastAPI:
    """Create the Agent Session Manager shell app and mount all enabled plugin modules.

    `reload` is called after the settings page saved, to load the chosen modules.
    """
    shutdown_hooks: list[Any] = []

    def _shutdown() -> None:
        for fn in reversed(shutdown_hooks):
            try:
                fn()
            except Exception:
                pass

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        try:
            yield
        finally:
            _shutdown()

    app = FastAPI(title=APP_TITLE, version="2.0.0", docs_url=None, redoc_url=None, openapi_url=None, lifespan=_lifespan)
    register_error_handlers(app)
    kwargs_by_id = module_kwargs or {}
    resolved_home = (home or Path.home()).resolve()
    migrate_old_config(resolved_home)
    ws_root = workspace_root()
    telemetry = TelemetryBus()
    app.state.telemetry = telemetry
    app.state.shutdown = _shutdown
    asset_prefix = f"/v/{uuid.uuid4().hex[:12]}"
    app.add_middleware(VersionedAssets)

    @app.middleware("http")
    async def security_middleware(request: Request, call_next: Any) -> Response:
        started = time.monotonic()
        host = (request.headers.get("host") or "").split(":")[0].lower()
        if host and host not in ALLOWED_HOSTS:
            return JSONResponse({"detail": "Forbidden host"}, status_code=403)

        if request.method in MUTATING_METHODS:
            origin = request.headers.get("origin")
            if origin:
                origin_host = (urlparse(origin).hostname or "").lower()
                if origin_host not in ALLOWED_HOSTS:
                    return JSONResponse({"detail": "Forbidden origin"}, status_code=403)
            if request.headers.get("x-requested-with") not in ALLOWED_CSRF_HEADERS:
                return JSONResponse({"detail": "Missing CSRF header"}, status_code=403)

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = CSP_POLICY

        path = request.url.path
        if not path.startswith("/api/"):
            # ES modules are imported without a version in the URL: without this a browser can
            # keep an old module from the heuristic cache next to a new one after an update.
            # no-cache still allows a cheap 304 through the ETag.
            response.headers.setdefault("Cache-Control", "no-cache")
        if path.startswith("/api/") and path not in ("/api/events", "/api/telemetry"):
            dur_ms = (time.monotonic() - started) * 1000.0
            req_len = int(request.headers.get("content-length") or 0)
            res_len = int(response.headers.get("content-length") or 0)
            telemetry.record(
                "in",
                request.method,
                path,
                status=response.status_code,
                duration_ms=dur_ms,
                bytes_count=req_len,
                detail=f"res {res_len}B" if res_len else "",
            )
        return response

    app.mount("/static", StaticFiles(directory=str(CORE_STATIC_DIR)), name="core-static")
    app.mount("/core/static", StaticFiles(directory=str(CORE_STATIC_DIR)), name="core-static-rel")

    loaded = sort_by_depends(list(modules)) if modules is not None else discover_modules(allowlist=enabled_modules)
    module_meta: list[dict[str, Any]] = []
    runtimes: list[tuple[ModuleManifest, ModuleRuntime]] = []

    for mod in loaded:
        cfg = kwargs_by_id.get(mod.id, {})
        if mod.build is not None:
            ctx = ModuleContext(
                home=resolved_home,
                config_dir=config_dir(resolved_home),
                workspace_root=ws_root,
                kwargs=dict(cfg),
            )
            rt = mod.build(ctx)
        else:
            router = mod.build_router(**cfg) if mod.build_router else None
            rt = ModuleRuntime(router=router, fingerprint=mod.fingerprint, badge_counts=mod.badge_counts)
        runtimes.append((mod, rt))
        if rt.on_shutdown is not None:
            shutdown_hooks.append(rt.on_shutdown)
        if rt.router is not None:
            if mod.api_prefix:
                app.include_router(rt.router, prefix=mod.api_prefix)
            else:
                app.include_router(rt.router)
        if mod.static_dir.is_dir():
            app.mount(
                f"/modules/{mod.id}/static",
                StaticFiles(directory=str(mod.static_dir)),
                name=f"mod-{mod.id}-static",
            )
        module_meta.append(
            {
                "id": mod.id,
                "title": mod.title,
                "app_id": mod.app_id or mod.id,
                "app_title": mod.app_title or mod.title,
                "app_order": mod.app_order,
                "entry": f"{asset_prefix}/modules/{mod.id}/static/{mod.entry_js}",
                "css": [f"{asset_prefix}/modules/{mod.id}/static/{c}" for c in mod.css],
                "nav_tabs": [
                    {
                        "id": t.id,
                        "label": t.label,
                        "shortcut": t.shortcut,
                        "has_live_dot": t.has_live_dot,
                    }
                    for t in mod.nav_tabs
                ],
            }
        )

    @app.get("/", include_in_schema=False)
    def index() -> HTMLResponse:
        page = (CORE_STATIC_DIR / "index.html").read_text(encoding="utf-8")
        for asset in ("css/main.css", "js/shell.js"):
            page = page.replace(f'"/static/{asset}"', f'"{asset_prefix}/core/static/{asset}"')
        return HTMLResponse(page)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        # Browsers still probe /favicon.ico before reading <link rel="icon">.
        return FileResponse(CORE_STATIC_DIR / "favicon.svg", media_type="image/svg+xml")

    @app.get("/api/modules")
    def get_modules() -> dict[str, Any]:
        found = look_around(ws_root, resolved_home)
        missing = {m.id: m.missing(found) for m, _rt in runtimes if m.missing is not None}
        return {
            "modules": [{**meta, "missing": missing.get(meta["id"], "")} for meta in module_meta],
            "owner": owner_name(resolved_home),
            "setup_needed": reload is not None and setup_needed(resolved_home),
        }

    app.include_router(build_setup_router(resolved_home, reload))

    @app.get("/api/overview")
    async def get_overview() -> dict[str, Any]:
        """Collect initial badge counts across all enabled modules concurrently."""
        providers = [(m.id, rt.badge_counts) for m, rt in runtimes if rt.badge_counts is not None]

        async def _fetch(mid: str, fn: Any) -> dict[str, int | str]:
            try:
                res = await asyncio.to_thread(fn)
                return dict(res) if isinstance(res, dict) else {}
            except Exception:
                return {}

        results = await asyncio.gather(*(_fetch(mid, fn) for mid, fn in providers))
        badges: dict[str, int | str] = {}
        for part in results:
            badges.update(part)
        return {"badges": badges}

    @app.get("/api/telemetry")
    def get_telemetry(limit: int = 80) -> dict[str, Any]:
        return telemetry.snapshot(limit=max(1, min(limit, 200)))

    @app.post("/api/telemetry/clear")
    def post_clear_telemetry() -> dict[str, Any]:
        telemetry.clear()
        return {"cleared": True}

    @app.get("/api/events")
    async def stream_events(request: Request) -> StreamingResponse:
        """Stream lightweight SSE notifications whenever a module's on-disk state changes."""
        watched = [(m.id, rt.fingerprint) for m, rt in runtimes if rt.fingerprint is not None]

        async def _event_gen():
            last: dict[str, str] = {}
            for mid, fn in watched:
                try:
                    last[mid] = await asyncio.to_thread(fn)
                except OSError:
                    last[mid] = ""
            last_seq, _ = telemetry.since(0)
            ticks = 0
            while True:
                if await request.is_disconnected():
                    break
                await asyncio.sleep(1.5)
                ticks += 1
                emitted = False
                for mid, fn in watched:
                    try:
                        curr = await asyncio.to_thread(fn)
                    except OSError:
                        continue
                    if curr != last.get(mid):
                        last[mid] = curr
                        emitted = True
                        ev_rec = telemetry.record("out", "SSE", f"module_changed:{mid}", status=200)
                        yield f"event: module_changed\ndata: {json.dumps({'module': mid})}\n\n"
                        yield f"event: telemetry\ndata: {json.dumps(ev_rec)}\n\n"
                new_seq, fresh_tel = telemetry.since(last_seq)
                if fresh_tel:
                    last_seq = new_seq
                    emitted = True
                    for item in fresh_tel[-10:]:
                        yield f"event: telemetry\ndata: {json.dumps(item)}\n\n"
                if not emitted and ticks % 8 == 0:
                    yield ": ping\n\n"

        return StreamingResponse(
            _event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


class ConsoleApp:
    """The app that runs: rebuilt when the settings are saved, so nobody has to restart it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._apps: list[FastAPI] = []
        self.rebuild()

    def rebuild(self) -> None:
        with self._lock:
            migrate_old_config()
            # Before the first choice no module runs: some write files for the folder they are given.
            self._apps.append(create_app(modules=[] if setup_needed() else None, reload=self.rebuild))

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "lifespan":
            await self._apps[-1](scope, receive, send)
            return
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                # An earlier app can have started processes in a module that is switched off now.
                for built in self._apps:
                    await asyncio.to_thread(built.state.shutdown)
                await send({"type": "lifespan.shutdown.complete"})
                return


app = ConsoleApp()
