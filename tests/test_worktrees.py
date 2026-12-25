"""Unit and API tests for modules/worktrees."""

from __future__ import annotations

from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from core.app import create_app
from core.module_api import ModuleManifest
from modules.worktrees import module as wt_mod
from modules.worktrees import service as wt_svc


def _init_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(path), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], check=True)
    (path / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "init"], check=True, capture_output=True)


def test_worktrees_lifecycle_and_safety(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    repo = ws / "demo-repo"
    _init_repo(repo)

    manifest = ModuleManifest(
        id="worktrees",
        title="Worktrees",
        static_dir=wt_mod.MODULE.static_dir,
        nav_tabs=wt_mod.MODULE.nav_tabs,
        build_router=lambda: wt_mod.build_router(workspace_root=ws),
        fingerprint=lambda: wt_svc.worktrees_fingerprint(root=ws),
        order=40,
    )
    app = create_app(modules=[manifest])
    client = TestClient(app)

    res = client.get("/api/worktrees")
    assert res.status_code == 200
    body = res.json()
    assert len(body["repos"]) == 1
    assert len(body["worktrees"]) == 1
    assert body["worktrees"][0]["is_main"] is True

    # Reject path traversal outside workspace
    bad = client.post(
        "/api/worktrees/add",
        json={"repo": "demo-repo", "branch": "feat-1", "path": "../escape", "create_branch": True},
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert bad.status_code == 400

    # Create linked worktree with new branch
    add_res = client.post(
        "/api/worktrees/add",
        json={"repo": "demo-repo", "branch": "feat-1", "path": "demo-repo-feat-1", "create_branch": True},
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert add_res.status_code == 200
    wt_dir = ws / "demo-repo-feat-1"
    assert wt_dir.is_dir()

    listed = client.get("/api/worktrees").json()["worktrees"]
    assert len(listed) == 2

    # Refuse removing main worktree
    rm_main = client.post(
        "/api/worktrees/remove",
        json={"repo": "demo-repo", "path": str(repo)},
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert rm_main.status_code == 400

    # Remove linked worktree
    rm_wt = client.post(
        "/api/worktrees/remove",
        json={"repo": "demo-repo", "path": str(wt_dir)},
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert rm_wt.status_code == 200
    assert not wt_dir.exists()

    # Prune works
    prune_res = client.post(
        "/api/worktrees/prune",
        json={"repo": "demo-repo"},
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert prune_res.status_code == 200
