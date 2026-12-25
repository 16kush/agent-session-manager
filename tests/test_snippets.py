"""Unit and API tests for modules/snippets."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from core.app import create_app
from core.module_api import ModuleManifest
from modules.snippets import module as snip_mod
from modules.snippets import service as snip_svc


def test_extract_vars() -> None:
    assert snip_svc.extract_vars("./odoo-bin -d {{db}} --test-tags {{tag}} -d {{db}}") == ["db", "tag"]


def test_snippets_crud_api(tmp_path: Path) -> None:
    store = tmp_path / "snippets.json"
    manifest = ModuleManifest(
        id="snippets",
        title="Snippets",
        static_dir=snip_mod.MODULE.static_dir,
        nav_tabs=snip_mod.MODULE.nav_tabs,
        build_router=lambda: snip_mod.build_router(snippets_file=store),
        fingerprint=lambda: snip_svc.snippets_fingerprint(path=store),
        order=60,
    )
    app = create_app(modules=[manifest])
    client = TestClient(app)

    empty = client.get("/api/snippets")
    assert empty.status_code == 200
    assert empty.json()["total_count"] == 0

    created = client.post(
        "/api/snippets",
        json={
            "title": "Odoo Test Tag",
            "category": "odoo",
            "tags": ["test", "orm"],
            "body": "./odoo-bin -d {{db}} --test-tags {{tag}}",
        },
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert created.status_code == 200
    snip_id = created.json()["id"]
    assert created.json()["vars"] == ["db", "tag"]

    updated = client.put(
        f"/api/snippets/{snip_id}",
        json={
            "title": "Odoo Test Tag v2",
            "category": "odoo",
            "tags": ["test"],
            "body": "./odoo-bin -d {{db}} --stop-after-init",
        },
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert updated.status_code == 200
    assert updated.json()["vars"] == ["db"]

    deleted = client.delete(
        f"/api/snippets/{snip_id}",
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert deleted.status_code == 200
    assert client.get("/api/snippets").json()["total_count"] == 0


def test_corrupt_store_is_never_overwritten(tmp_path) -> None:
    from fastapi.testclient import TestClient

    from core.app import create_app

    store = tmp_path / "snippets.json"
    broken = '[{"id": "a1", "title": "keep me", "body": "x", "category": "shell"},'  # truncated write
    store.write_text(broken, encoding="utf-8")
    client = TestClient(create_app(enabled_modules={"snippets"}, module_kwargs={"snippets": {"snippets_file": store}}))
    headers = {"X-Requested-With": "agent-ctl"}

    assert client.get("/api/snippets").status_code == 409
    res = client.post("/api/snippets", json={"title": "new", "body": "echo", "category": "shell"}, headers=headers)
    assert res.status_code == 409
    assert "nothing was changed" in res.json()["detail"]
    assert store.read_text(encoding="utf-8") == broken
