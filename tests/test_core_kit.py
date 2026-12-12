"""Unit and integration tests for Phase 3 core contract, helpers, and jobs."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from fastapi import APIRouter
from fastapi.testclient import TestClient
import pytest

from core.app import create_app
from core.errors import BadRequest, Conflict, Forbidden, NotFound
from core.fingerprint import stat_fingerprint, ttl_cache
from core.jobs import JobRegistry, LogBuffer
from core.module_api import ModuleContext, ModuleManifest, ModuleRuntime, sort_by_depends
from core.store import JsonStore, StoreCorruptError
from core.workspace import discover_repos, run_git, validate_git_ref, workspace_root


def test_core_errors_and_bare_valueerror_unmapped(tmp_path: Path) -> None:
    def _build(ctx: ModuleContext) -> ModuleRuntime:
        r = APIRouter()

        @r.get("/bad")
        def _bad():
            raise BadRequest("bad input")

        @r.get("/missing")
        def _missing():
            raise NotFound("no such item")

        @r.get("/conflict")
        def _conflict():
            raise Conflict("already exists")

        @r.get("/forbidden")
        def _forbidden():
            raise Forbidden("nope")

        @r.get("/raw-value-error")
        def _raw():
            raise ValueError("internal bug")

        return ModuleRuntime(router=r)

    mod = ModuleManifest(
        id="err_mod",
        title="Err",
        static_dir=tmp_path,
        api_prefix="/api/err_mod",
        build=_build,
    )
    app = create_app(modules=[mod], home=tmp_path)
    client = TestClient(app, raise_server_exceptions=False)

    assert client.get("/api/err_mod/bad").status_code == 400
    assert client.get("/api/err_mod/missing").status_code == 404
    assert client.get("/api/err_mod/conflict").status_code == 409
    assert client.get("/api/err_mod/forbidden").status_code == 403
    assert client.get("/api/err_mod/raw-value-error").status_code == 500


def test_json_store_atomic_and_corrupt_protection(tmp_path: Path) -> None:
    p = tmp_path / "items.json"
    store = JsonStore(p, default=[])
    assert store.read() == []

    data, added = store.mutate(lambda rows: rows.append({"id": 1}) or "ok")
    assert added == "ok"
    assert data == [{"id": 1}]
    assert store.read() == [{"id": 1}]

    p.write_text("{corrupt", encoding="utf-8")
    with pytest.raises(StoreCorruptError):
        store.read()

    p.write_text('{"wrong": "type"}', encoding="utf-8")
    with pytest.raises(StoreCorruptError):
        store.read()


def test_fingerprint_and_ttl_cache(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("hi", encoding="utf-8")
    fp1 = stat_fingerprint([tmp_path], recursive=True)
    time.sleep(0.01)
    f.write_text("hello", encoding="utf-8")
    fp2 = stat_fingerprint([tmp_path], recursive=True)
    assert fp1 != fp2

    calls = 0

    @ttl_cache(0.5)
    def _compute(x: int) -> int:
        nonlocal calls
        calls += 1
        return x * 2

    assert _compute(3) == 6
    assert _compute(3) == 6
    assert calls == 1
    _compute.clear()
    assert _compute(3) == 6
    assert calls == 2


def test_workspace_helpers(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KUSH_WORKSPACE_DIR", str(tmp_path))
    assert workspace_root() == tmp_path.resolve()

    repo = tmp_path / "demo"
    (repo / ".git").mkdir(parents=True)
    assert discover_repos() == [repo]
    assert validate_git_ref("19.0-fix-auth") == "19.0-fix-auth"
    with pytest.raises(ValueError):
        validate_git_ref("--orphan")

    proc = run_git(["--version"], read_only=True)
    assert proc.returncode == 0


def test_manifest_depends_css_ctx_and_shutdown(tmp_path: Path) -> None:
    events: list[str] = []

    def _build_base(ctx: ModuleContext) -> ModuleRuntime:
        events.append(f"build:base:{ctx.home == tmp_path}")
        return ModuleRuntime(on_shutdown=lambda: events.append("shutdown:base"))

    def _build_child(ctx: ModuleContext) -> ModuleRuntime:
        events.append("build:child")
        return ModuleRuntime(on_shutdown=lambda: events.append("shutdown:child"))

    child = ModuleManifest(
        id="child",
        title="Child",
        static_dir=tmp_path,
        depends=("base",),
        css=("style.css",),
        order=10,
        build=_build_child,
    )
    base = ModuleManifest(
        id="base",
        title="Base",
        static_dir=tmp_path,
        order=20,
        build=_build_base,
    )
    ordered = sort_by_depends([child, base])
    assert [m.id for m in ordered] == ["base", "child"]

    app = create_app(modules=[child, base], home=tmp_path)
    with TestClient(app) as client:
        mods = client.get("/api/modules").json()["modules"]
        assert mods[1]["css"][0].endswith("/modules/child/static/style.css")
    assert events == ["build:base:True", "build:child", "shutdown:child", "shutdown:base"]


def test_jobs_buffer_and_sigterm_sigkill_stop() -> None:
    buf = LogBuffer(maxlen=2)
    buf.append("a")
    buf.append("b")
    buf.append("c")
    seq, items = buf.since(1)
    assert seq == 3
    assert [i["text"] for i in items] == ["b", "c"]

    reg = JobRegistry(max_jobs=5)
    job = reg.start([sys.executable, "-c", "import time; print('ready', flush=True); time.sleep(30)"])
    assert job.wait(timeout=0.1) is False
    reg.shutdown_all(grace=0.5)
    assert job.to_summary()["status"] == "stopped"
