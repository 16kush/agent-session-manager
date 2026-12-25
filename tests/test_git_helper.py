"""Tests for app/services/git_helper.py and /api/git/* endpoints."""

from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import pytest

from core.app import create_app
from modules.git_manager.service import BUNDLED_HELPER, discover_repos, find_git_helper, list_repo_statuses, validate_git_ref


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def test_validate_git_ref():
    assert validate_git_ref("saas-19.4-fix-foo") == "saas-19.4-fix-foo"
    assert validate_git_ref("master") == "master"
    for bad in ("--orphan", "-f", "../evil", "a..b", "bad branch", "foo.lock", ""):
        with pytest.raises(ValueError):
            validate_git_ref(bad)


def test_discover_and_api_git_helper(tmp_path: Path):
    ws = tmp_path / "Workspace"
    repo_a = ws / "odoo"
    repo_b = ws / "ai" / "tool"
    _init_repo(repo_a)
    _init_repo(repo_b)
    (repo_b / "README.md").write_text("dirty\n", encoding="utf-8")

    found = discover_repos(root=ws, depth=2)
    assert [p.name for p in found] == ["tool", "odoo"]

    statuses = {s["name"]: s for s in list_repo_statuses(root=ws, depth=2)}
    assert statuses["odoo"]["branch"] == "main"
    assert statuses["odoo"]["dirty"] is False
    assert statuses["tool"]["dirty"] is True

    helper = ws / "git-helper.sh"
    helper.write_text("#!/usr/bin/env bash\necho \"ARGS:$*\"\n", encoding="utf-8")
    helper.chmod(0o755)

    client = TestClient(
        create_app(
            enabled_modules={"git_manager"},
            module_kwargs={"git_manager": {"git_root": ws, "git_helper_path": helper}},
        ),
        headers={"X-Requested-With": "agent-ctl"},
    )
    res = client.get("/api/git/repos")
    assert res.status_code == 200
    assert res.json()["total_count"] == 2
    assert res.json()["helper_available"] is True

    def _wait_job(job_id: str) -> dict:
        import time

        for _ in range(50):
            jr = client.get(f"/api/git/jobs/{job_id}")
            assert jr.status_code == 200
            data = jr.json()
            if data["status"] != "running":
                return data
            time.sleep(0.02)
        raise AssertionError("Job did not finish in time")

    run_res = client.post(
        "/api/git/run",
        json={"command": "cleanup", "repos": ["odoo"], "dry_run": True, "assume_yes": True},
    )
    assert run_res.status_code == 200
    job1 = _wait_job(run_res.json()["job_id"])
    assert job1["ok"] is True
    assert "ARGS:-n -y -r odoo cleanup" in job1["output"]

    chk_res = client.post(
        "/api/git/run",
        json={"command": "checkout", "branch": "19.0-fix", "version": "19.0", "create_odoo": True},
    )
    assert chk_res.status_code == 200
    job2 = _wait_job(chk_res.json()["job_id"])
    assert job2["ok"] is True
    assert "ARGS:-o checkout 19.0-fix 19.0" in job2["output"]

    # Invalid command and flag injection blocked with 400
    assert client.post("/api/git/run", json={"command": "rm -rf"}).status_code == 400
    assert client.post("/api/git/run", json={"command": "checkout", "branch": "--orphan"}).status_code == 400
    assert client.post("/api/git/run", json={"command": "checkout", "branch": "19.0-fix", "version": "19"}).status_code == 400

    # Cancellation works cleanly on long-running jobs
    slow_helper = ws / "slow-helper.sh"
    slow_helper.write_text("#!/usr/bin/env bash\necho 'fetching...'\nsleep 30\n", encoding="utf-8")
    slow_helper.chmod(0o755)
    slow_client = TestClient(
        create_app(
            enabled_modules={"git_manager"},
            module_kwargs={"git_manager": {"git_root": ws, "git_helper_path": slow_helper}},
        ),
        headers={"X-Requested-With": "agent-ctl"},
    )
    slow_job = slow_client.post("/api/git/run", json={"command": "fetch"}).json()["job_id"]
    cancel_res = slow_client.post(f"/api/git/jobs/{slow_job}/cancel")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] in ("running", "cancelled")

    # Queueing: second & third commands queue while first is running, can cancel queued before execution
    q_helper = ws / "queue-helper.sh"
    q_helper.write_text("#!/usr/bin/env bash\necho \"START:$*\"\nsleep 0.4\necho \"END:$*\"\n", encoding="utf-8")
    q_helper.chmod(0o755)
    q_client = TestClient(
        create_app(
            enabled_modules={"git_manager"},
            module_kwargs={"git_manager": {"git_root": ws, "git_helper_path": q_helper}},
        ),
        headers={"X-Requested-With": "agent-ctl"},
    )
    j1 = q_client.post("/api/git/run", json={"command": "fetch"}).json()
    j2 = q_client.post("/api/git/run", json={"command": "pull"}).json()
    j3 = q_client.post("/api/git/run", json={"command": "gc"}).json()
    assert j1["status"] == "running"
    assert j2["status"] == "queued"
    assert j3["status"] == "queued"

    # List endpoint returns all jobs (persisted across refresh/navigation)
    listed = q_client.get("/api/git/jobs").json()
    ids = {j["job_id"] for j in listed["jobs"]}
    assert {j1["job_id"], j2["job_id"], j3["job_id"]}.issubset(ids)

    # Cancel j2 while still queued -> cancelled before execution
    c2 = q_client.post(f"/api/git/jobs/{j2['job_id']}/cancel").json()
    assert c2["status"] == "cancelled"
    assert "Cancelled before execution" in c2["output"]

    # Wait for j1 and j3 to finish (j3 auto-starts after j1)
    import time
    for _ in range(30):
        s3 = q_client.get(f"/api/git/jobs/{j3['job_id']}").json()
        if s3["status"] == "done":
            break
        time.sleep(0.1)
    assert s3["status"] == "done" and s3["ok"] is True

    # Dismissing finished job works; dismissing active job (if any) fails 400
    del_res = q_client.delete(f"/api/git/jobs/{j2['job_id']}")
    assert del_res.status_code == 200 and del_res.json()["deleted"] is True


def test_the_helper_of_the_app_is_used_unless_the_workspace_has_one(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("GIT_HELPER_PATH", raising=False)
    monkeypatch.setenv("GIT_HELPER_ROOT", str(tmp_path))
    assert find_git_helper() == BUNDLED_HELPER
    _init_repo(tmp_path / "shop")
    done = subprocess.run([str(BUNDLED_HELPER), "status"], capture_output=True, text=True)
    assert done.returncode == 0 and "shop" in done.stdout
    own = tmp_path / "git-helper.sh"
    own.write_text("#!/bin/sh\n")
    assert find_git_helper() == own
