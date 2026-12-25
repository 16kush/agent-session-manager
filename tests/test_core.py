"""Tests for Agent Session Manager core shell, module discovery, and security middleware."""

import re

from pathlib import Path

from fastapi.testclient import TestClient

from core.app import create_app


def test_core_discovers_modules_and_routes(tmp_path: Path) -> None:
    app = create_app(
        module_kwargs={
            "agent_session_manager": {"trash_dir": tmp_path / "trash", "meta_path": tmp_path / "meta.json"},
            "git_manager": {"git_root": tmp_path},
            "worktrees": {"workspace_root": tmp_path},
            "ai_usage": {"providers": []},
            "snippets": {"snippets_file": tmp_path / "snippets.json"},
        }
    )
    client = TestClient(app)
    res = client.get("/api/modules")
    assert res.status_code == 200
    ids = [m["id"] for m in res.json()["modules"]]
    # Modules that are not part of the public repository come on top of these.
    general = [
        "agent_session_manager",
        "git_manager",
        "ports_monitor",
        "worktrees",
        "review",
        "ai_usage",
        "snippets",
        "live_io",
    ]
    assert [i for i in ids if i in general] == general
    apps_by_id = {m["id"]: m["app_id"] for m in res.json()["modules"]}
    assert apps_by_id["git_manager"] == apps_by_id["worktrees"] == apps_by_id["review"] == "git"
    assert apps_by_id["ports_monitor"] == apps_by_id["live_io"] == "system"
    assert apps_by_id["agent_session_manager"] == "sessions"
    assert client.get("/").status_code == 200
    assert "<h1>Agent Session Manager</h1>" in client.get("/").text

    ov = client.get("/api/overview")
    assert ov.status_code == 200
    badges = ov.json()["badges"]
    assert "git" in badges and "snippets" in badges and badges["live_io"] == "ON"

    tel = client.get("/api/telemetry")
    assert tel.status_code == 200
    assert tel.json()["stats"]["in_count"] >= 2


def test_favicon_and_static_revalidation(tmp_path: Path) -> None:
    client = TestClient(
        create_app(
            enabled_modules={"agent_session_manager"},
            module_kwargs={
                "agent_session_manager": {"trash_dir": tmp_path / "trash", "meta_path": tmp_path / "meta.json"},
            },
        )
    )
    assert '<link rel="icon" type="image/svg+xml" href="/static/favicon.svg"' in client.get("/").text
    for path in ("/favicon.ico", "/static/favicon.svg"):
        res = client.get(path)
        assert res.status_code == 200, path
        assert res.headers["content-type"].startswith("image/svg+xml"), path
        assert res.content.startswith(b"<svg"), path

    # Unversioned ES modules must be revalidated, or a browser mixes old and new code after an update.
    for path in ("/", "/static/js/shell.js", "/modules/agent_session_manager/static/view.js"):
        assert client.get(path).headers.get("cache-control") == "no-cache", path
    assert "cache-control" not in client.get("/api/modules").headers


def test_core_assets_are_versioned_per_start(tmp_path: Path) -> None:
    """Each start serves code under new URLs, so a browser cannot reuse modules cached by an older run."""

    def boot() -> TestClient:
        return TestClient(
            create_app(
                enabled_modules={"agent_session_manager"},
                module_kwargs={
                    "agent_session_manager": {"trash_dir": tmp_path / "trash", "meta_path": tmp_path / "meta.json"},
                },
            )
        )

    client = boot()
    page = client.get("/").text
    shell = re.search(r'<script type="module" src="(/v/[^/"]+)/core/static/js/shell.js"', page)
    assert shell, page
    prefix = shell.group(1)
    assert f'href="{prefix}/core/static/css/main.css"' in page
    entry = client.get("/api/modules").json()["modules"][0]["entry"]
    assert entry == f"{prefix}/modules/agent_session_manager/static/index.js"
    for path in (f"{prefix}/core/static/js/shell.js", entry, f"{prefix}/modules/agent_session_manager/static/view.js"):
        res = client.get(path)
        assert res.status_code == 200, path
        assert res.headers["content-type"].startswith("text/javascript"), path
    assert client.get(f"{prefix}/api/modules").status_code == 404, "the prefix is for static files only"
    assert prefix not in boot().get("/").text, "a restart must change the asset URLs"

    # Absolute imports would escape the versioned prefix and load a second, possibly cached copy.
    root = Path(__file__).resolve().parents[1]
    for js in [*root.glob("modules/*/static/**/*.js"), *root.glob("core/static/js/**/*.js")]:
        assert not re.search(r"""from\s+["']/""", js.read_text()), f"absolute import in {js.relative_to(root)}"


def test_core_module_allowlist_disables_unlisted_modules(tmp_path: Path) -> None:
    app = create_app(
        enabled_modules={"git_manager"},
        module_kwargs={"git_manager": {"git_root": tmp_path}},
    )
    client = TestClient(app)
    mods = client.get("/api/modules").json()["modules"]
    assert [m["id"] for m in mods] == ["git_manager"]
    assert client.get("/api/git/repos").status_code == 200
    assert client.get("/api/sessions").status_code == 404


def test_module_fingerprints_detect_changes(tmp_path: Path) -> None:
    import subprocess
    from modules.git_manager.service import git_fingerprint

    ws = tmp_path / "ws"
    repo = ws / "demo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    fp1 = git_fingerprint(root=ws, depth=2)

    (repo / "a.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True)
    fp2 = git_fingerprint(root=ws, depth=2)
    assert fp1 != fp2


def test_core_disabled_modules_from_config_and_env(tmp_path: Path, monkeypatch) -> None:
    cfg = Path.home() / ".config" / "agent-session-manager" / "config.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    old = cfg.read_text(encoding="utf-8") if cfg.exists() else None
    cfg.write_text('{"disabled_modules": ["snippets", "ai_usage"]}', encoding="utf-8")
    monkeypatch.setenv("ASM_DISABLED_MODULES", "live_io")
    try:
        app = create_app(
            module_kwargs={
                "agent_session_manager": {"trash_dir": tmp_path / "trash", "meta_path": tmp_path / "meta.json"},
                "git_manager": {"git_root": tmp_path},
                "worktrees": {"workspace_root": tmp_path},
            }
        )
        ids = [m["id"] for m in TestClient(app).get("/api/modules").json()["modules"]]
        assert "snippets" not in ids and "ai_usage" not in ids and "live_io" not in ids
        assert "ports_monitor" in ids and "git_manager" in ids
        # An explicit allowlist ignores the disabled list.
        app2 = create_app(
            enabled_modules={"snippets"}, module_kwargs={"snippets": {"snippets_file": tmp_path / "s.json"}}
        )
        assert [m["id"] for m in TestClient(app2).get("/api/modules").json()["modules"]] == ["snippets"]
    finally:
        if old is None:
            cfg.unlink()
        else:
            cfg.write_text(old, encoding="utf-8")
