# Engineering & Security Checklist

## 1. Architecture (`core/` + `modules/`)
- [x] **Core Contract (`core/`)**:
  - `module_api.py` — `ModuleManifest` (`depends`, `css`, `api_prefix`, `build(ctx) -> ModuleRuntime`), `ModuleContext`, and topological dependency ordering.
  - `app.py` — FastAPI shell, security middleware, SSE change stream (`/api/events`), and lifespan shutdown hooks.
  - `errors.py`, `store.py`, `fingerprint.py`, `workspace.py`, `jobs.py`, `providers.py` — Shared typed HTTP errors, atomic `JsonStore`, stat/TTL caching, safe git helpers, process job runner, and shared session provider singletons.
- [x] **Core Frontend & Kit (`core/static/js/`)**:
  - `shell.js` — Module loader, `drawer.open/close`, `AbortSignal` (`signal`), `onKey`, persisted `state()`, CSS loader, and unmount cleanup.
  - `kit/` — `html.js`, `api.js`, `list-state.js`, `table.js`, `actions.js`, `log_console.js`, `module.js`.
- [x] **Launchers**: `run.sh` (daily launcher without `--reload`) and `dev.sh` (development launcher with `--reload`).

## 2. Security
- [x] **Localhost & CSRF**: Binds to `127.0.0.1`, validates `Host` / `Origin` allowlist, and enforces `X-Requested-With` (`kush-ui` / `agent-ctl`) on mutating requests.
- [x] **Strict CSP & Headers**: `default-src 'self'`, `script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, `base-uri 'self'`, `form-action 'self'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- [x] **Disabled Debug Docs**: `docs_url=None, redoc_url=None, openapi_url=None` in FastAPI.
- [x] **Path, PG, & Git Safety**: Symlinks skipped on trash/restore, `JsonStore` refuses corrupt overwrites, `psql` queries passed via stdin with `:'var'` / `quote_literal`, and `KUSH_PG_EXCLUDE_DBS` enforced.

## 3. Testing & Verification
- [x] Automated backend, security, and Hoot suite (`./venv/bin/pytest -q`).
- [x] JS syntax checks (`node --check` on `core/static/js/*.js`, `core/static/js/kit/*.js`, `modules/*/static/*.js`).
- [x] JS Hoot suites (`node tests/js/ui.test.mjs`, `node tests/js/kit.test.mjs`).
- [x] Sandbox E2E Playwright flows (`./venv/bin/python tests/e2e/flows.py`).
