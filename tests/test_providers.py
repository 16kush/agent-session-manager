import json
import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.app import create_app as _core_create_app
from modules.agent_session_manager.providers.agy import AgyProvider
from modules.agent_session_manager.providers.claude import ClaudeProvider
from modules.agent_session_manager.providers.gemini import GeminiProvider


def create_app(**kwargs):
    return _core_create_app(
        enabled_modules={"agent_session_manager"},
        module_kwargs={"agent_session_manager": kwargs},
    )


def _seed_claude(tmp_path: Path) -> tuple[Path, Path]:
    base = tmp_path / "claude"
    proj = base / "projects" / "-home-user-demo"
    proj.mkdir(parents=True)

    sid = "11111111-1111-1111-1111-111111111111"
    (proj / f"{sid}.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"type": "user", "timestamp": "2026-12-01T10:00:00Z", "message": {"content": "Fix login bug"}}),
                json.dumps({"type": "assistant", "timestamp": "2026-12-01T10:01:00Z", "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "/app/login.py"}}, {"type": "text", "text": "Done."}]}}),
                json.dumps({"type": "ai-title", "aiTitle": "Login bug fix"}),
                json.dumps({"type": "custom-title", "customTitle": "Auth-Fix"}),
            ]
        ),
        encoding="utf-8",
    )
    (proj / "agent-sub1.jsonl").write_text(
        json.dumps({"type": "user", "timestamp": "2026-12-01T10:02:00Z", "message": {"content": "Subagent noise"}}),
        encoding="utf-8",
    )

    active_sid = "22222222-2222-2222-2222-222222222222"
    (proj / f"{active_sid}.jsonl").write_text(
        json.dumps({"type": "user", "timestamp": "2026-12-02T10:00:00Z", "message": {"content": "Active task"}}),
        encoding="utf-8",
    )
    sess_dir = base / "sessions"
    sess_dir.mkdir(parents=True)
    (sess_dir / "active.json").write_text(json.dumps({"sessionId": active_sid, "pid": os.getpid()}), encoding="utf-8")

    tmp_proj = base / "projects" / "-tmp-eval-run"
    tmp_proj.mkdir(parents=True)
    (tmp_proj / "33333333-3333-3333-3333-333333333333.jsonl").write_text(
        json.dumps({"type": "user", "timestamp": "2026-12-02T12:00:00Z", "message": {"content": "Eval run"}}),
        encoding="utf-8",
    )
    return base, tmp_path / "trash"


def _seed_gemini(tmp_path: Path) -> Path:
    base = tmp_path / "gemini"
    proj = base / "tmp" / "myrepo"
    chats = proj / "chats"
    chats.mkdir(parents=True)
    (proj / ".project_root").write_text("/home/user/myrepo", encoding="utf-8")
    (chats / "session-2026-12-01.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"sessionId": "gem-uuid-1", "startTime": "2026-12-01T08:00:00Z", "lastUpdated": "2026-12-01T08:05:00Z"}),
                json.dumps({"type": "user", "timestamp": "2026-12-01T08:00:00Z", "content": [{"text": "<session_context>\nSystem setup"}]}),
                json.dumps({"type": "user", "timestamp": "2026-12-01T08:00:01Z", "content": "Explain ORM"}),
                json.dumps({"type": "gemini", "timestamp": "2026-12-01T08:00:05Z", "toolCalls": [{"name": "read_file", "args": {"path": "orm.py"}}], "content": "Here is how it works."}),
            ]
        ),
        encoding="utf-8",
    )
    return base


def _seed_agy(tmp_path: Path) -> Path:
    base = tmp_path / "agy"
    (base / "conversations").mkdir(parents=True)
    (base / "brain" / "agy-1").mkdir(parents=True)
    (base / "conversations" / "agy-1.db").write_bytes(b"sqlite-placeholder-data")
    (base / "brain" / "agy-1" / "notes.md").write_text("notes", encoding="utf-8")

    db_path = base / "conversation_summaries.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE conversation_summaries (
            conversation_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT "",
            preview TEXT NOT NULL DEFAULT "", step_count INTEGER NOT NULL DEFAULT 0,
            last_modified_time TEXT NOT NULL, workspace_uris TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT "", not_fully_idle INTEGER NOT NULL DEFAULT 0,
            killed INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE conversations_fts USING fts5(
            conversation_id UNINDEXED, chunk_index UNINDEXED, archived UNINDEXED,
            last_modified_time UNINDEXED, user_body, agent_body
        )
        """
    )
    conn.execute(
        "INSERT INTO conversation_summaries VALUES ('agy-1', 'Refactor widget', 'preview', 4, '2026-12-03T12:00:00Z', '[\"file:///home/user/myrepo\"]', 'idle', 0, 0)"
    )
    conn.execute(
        "INSERT INTO conversations_fts VALUES ('agy-1', 0, 0, '2026-12-03T12:00:00Z', 'Refactor widget', 'Done!')"
    )
    conn.commit()
    conn.close()
    return base


def _seed_skills(tmp_path: Path) -> dict[str, list[Path]]:
    dirs: dict[str, list[Path]] = {}
    for cli in ("claude", "gemini", "agy"):
        skill_dir = tmp_path / "skills" / cli / "demo-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: demo-skill\ndescription: Shared skill for {cli}\n---\n\n# Demo Skill\nBody text.",
            encoding="utf-8",
        )
        dirs[cli] = [tmp_path / "skills" / cli]
    return dirs


@pytest.fixture()
def env(tmp_path: Path) -> tuple[TestClient, Path]:
    claude_dir, trash_dir = _seed_claude(tmp_path)
    app = create_app(
        providers={
            "claude": ClaudeProvider(base_dir=claude_dir, trash_dir=trash_dir),
            "gemini": GeminiProvider(base_dir=_seed_gemini(tmp_path), trash_dir=trash_dir),
            "agy": AgyProvider(base_dir=_seed_agy(tmp_path), trash_dir=trash_dir, ls_address="", csrf_token=""),
        },
        trash_dir=trash_dir,
        skill_dirs=_seed_skills(tmp_path),
    )
    return TestClient(app, headers={"X-Requested-With": "agent-ctl"}), trash_dir


def test_titles_and_resume_commands(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    data = client.get("/api/sessions").json()
    by_id = {s["id"]: s for s in data["sessions"]}

    assert data["stats"]["total_count"] == 4
    assert data["sessions"][0]["status"] == "active"
    assert by_id["11111111-1111-1111-1111-111111111111"]["title"] == "Auth-Fix — Login bug fix"
    assert "claude --resume 11111111-1111-1111-1111-111111111111" in by_id["11111111-1111-1111-1111-111111111111"]["resume_command"]
    assert by_id["gem-uuid-1"]["title"] == "Explain ORM"
    assert "gemini --resume gem-uuid-1" in by_id["gem-uuid-1"]["resume_command"]
    assert by_id["agy-1"]["project"] == "myrepo"
    assert "agy --resume agy-1" in by_id["agy-1"]["resume_command"]


@pytest.mark.parametrize(
    ("query", "expected_count", "expected_ids"),
    [
        ("", 4, None),
        ("provider=gemini", 1, {"gem-uuid-1"}),
        ("project=myrepo", 2, {"gem-uuid-1", "agy-1"}),
        ("q=ORM", 1, {"gem-uuid-1"}),
        ("include_temp=true", 5, None),
        ("provider=claude&project=myrepo", 0, set()),
    ],
)
def test_filters_preserve_dropdown_metadata(
    env: tuple[TestClient, Path],
    query: str,
    expected_count: int,
    expected_ids: set[str] | None,
) -> None:
    client, _ = env
    data = client.get(f"/api/sessions?{query}").json()
    assert len(data["sessions"]) == expected_count
    if expected_ids is not None:
        assert {s["id"] for s in data["sessions"]} == expected_ids
    assert set(data["stats"]["by_provider"]) == {"claude", "gemini", "agy"}
    assert {"demo", "myrepo"}.issubset(set(data["projects"]))


@pytest.mark.parametrize(
    "sort_by",
    ["updated_at", "size_bytes", "provider", "title", "project", "status", "message_count"],
)
@pytest.mark.parametrize("sort_dir", ["asc", "desc"])
def test_all_sort_columns_and_directions(env: tuple[TestClient, Path], sort_by: str, sort_dir: str) -> None:
    client, _ = env
    resp = client.get(f"/api/sessions?sort_by={sort_by}&sort_dir={sort_dir}")
    assert resp.status_code == 200
    rows = resp.json()["sessions"]
    if sort_by == "updated_at" and sort_dir == "desc":
        assert rows[0]["status"] == "active"
        idle_rows = [r for r in rows if r["status"] != "active"]
        vals = [r["updated_at"] for r in idle_rows]
        assert vals == sorted(vals, reverse=True)
        return
    vals = [r[sort_by].lower() if isinstance(r[sort_by], str) else r[sort_by] for r in rows]
    assert vals == sorted(vals, reverse=(sort_dir == "desc"))


def test_preview_active_guard_and_deletions(env: tuple[TestClient, Path]) -> None:
    client, trash_dir = env

    r_prev = client.get("/api/sessions/agy/agy-1")
    assert r_prev.status_code == 200
    assert r_prev.json()["messages"][0]["text"] == "Refactor widget"

    assert client.delete("/api/sessions/claude/22222222-2222-2222-2222-222222222222").status_code == 409

    r_del = client.delete("/api/sessions/claude/11111111-1111-1111-1111-111111111111")
    assert r_del.status_code == 200 and r_del.json()["deleted"] is True
    trash_folders = list(trash_dir.iterdir())
    assert len(trash_folders) == 1 and (trash_folders[0] / "manifest.json").is_file()

    r_bulk = client.post(
        "/api/sessions/bulk-delete",
        json={"items": [{"provider": "gemini", "id": "gem-uuid-1"}, {"provider": "agy", "id": "agy-1"}], "permanent": True},
    )
    assert r_bulk.status_code == 200
    assert r_bulk.json()["deleted_count"] == 2
    assert r_bulk.json()["freed_bytes"] > 0


def test_fulltext_export_and_trash_restore(env: tuple[TestClient, Path]) -> None:
    client, _ = env

    # Full-text search matches body text ("Here is how it works.") only when full_text=true
    assert len(client.get("/api/sessions?q=works&full_text=false").json()["sessions"]) == 0
    ft_hits = client.get("/api/sessions?q=works&full_text=true").json()["sessions"]
    assert {s["id"] for s in ft_hits} == {"gem-uuid-1"}
    assert {s["id"] for s in client.get("/api/sessions?q=Done&full_text=true").json()["sessions"]} == {
        "11111111-1111-1111-1111-111111111111",
        "agy-1",
    }

    # Export clean Markdown
    exp = client.get("/api/sessions/gemini/gem-uuid-1/export")
    assert exp.status_code == 200
    assert "# Explain ORM" in exp.text and "## User" in exp.text and "## Assistant" in exp.text

    # Trash -> list -> restore -> verify back in /api/sessions
    assert client.delete("/api/sessions/claude/11111111-1111-1111-1111-111111111111").status_code == 200
    trash = client.get("/api/trash").json()
    assert trash["total_count"] == 1
    tid = trash["items"][0]["trash_id"]
    assert client.post(f"/api/trash/{tid}/restore").status_code == 200
    assert client.get("/api/trash").json()["total_count"] == 0
    assert any(s["id"] == "11111111-1111-1111-1111-111111111111" for s in client.get("/api/sessions").json()["sessions"])

    # Empty trash
    assert client.delete("/api/sessions/gemini/gem-uuid-1").status_code == 200
    assert client.delete("/api/trash").json()["emptied"] is True
    assert client.get("/api/trash").json()["total_count"] == 0


def test_skills_live_and_timelines_all_clis(env: tuple[TestClient, Path]) -> None:
    client, _ = env

    # Skills discovered across all 3 CLIs
    skills = client.get("/api/skills?q=demo").json()["skills"]
    assert len(skills) == 1
    assert set(skills[0]["providers"]) == {"claude", "gemini", "agy"}

    # Live agents endpoint returns active sessions (including recent Gemini & active Claude)
    live = client.get("/api/live").json()
    assert live["total_count"] >= 1
    assert any(a["id"] == "22222222-2222-2222-2222-222222222222" for a in live["agents"])

    # Workflow timelines across Claude, Gemini, and agy
    c_tl = client.get("/api/sessions/claude/11111111-1111-1111-1111-111111111111").json()["timeline"]
    assert any(t["kind"] == "tool" and t["name"] == "Edit" and "/app/login.py" in t["detail"] for t in c_tl)

    g_tl = client.get("/api/sessions/gemini/gem-uuid-1").json()["timeline"]
    assert any(t["kind"] == "tool" and t["name"] == "read_file" for t in g_tl)

    a_tl = client.get("/api/sessions/agy/agy-1").json()["timeline"]
    assert len(a_tl) == 2 and a_tl[0]["kind"] == "user"


def test_compact_runs_each_cli_own_command(tmp_path: Path, monkeypatch) -> None:
    from modules.agent_session_manager.providers import agy as agy_mod, claude as claude_mod

    idle, active = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
    claude_dir, trash_dir = _seed_claude(tmp_path)
    agy_dir = _seed_agy(tmp_path)
    home = tmp_path / "home"
    (home / ".gemini").mkdir(parents=True)
    (home / ".claude").symlink_to(claude_dir)
    (home / ".gemini" / "antigravity-cli").symlink_to(agy_dir)
    monkeypatch.setattr(Path, "home", lambda: home)

    project = tmp_path / "demo"
    project.mkdir()
    c_file = claude_dir / "projects" / "-home-user-demo" / f"{idle}.jsonl"
    with c_file.open("a", encoding="utf-8") as fh:
        fh.write(
            "\n"
            + json.dumps(
                {
                    "type": "user",
                    "cwd": str(project),
                    "timestamp": "2026-12-01T10:02:00Z",
                    "message": {"content": "more"},
                }
            )
            + "\n"
        )

    calls: list[tuple[list[str], Path | None]] = []

    def fake_run(argv: list[str], cwd: Path | None = None) -> tuple[bool, str]:
        calls.append((argv, cwd))
        if argv[0] == "/bin/claude":
            with c_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"type": "system", "subtype": "compact_boundary"}) + "\n")
        return True, "done"

    for mod in (claude_mod, agy_mod):
        monkeypatch.setattr(mod, "resolve_cli", lambda name: f"/bin/{name}")
        monkeypatch.setattr(mod, "run_cli_compact", fake_run)

    client = TestClient(
        create_app(
            providers={
                "claude": ClaudeProvider(base_dir=home / ".claude", trash_dir=trash_dir),
                "gemini": GeminiProvider(base_dir=_seed_gemini(tmp_path), trash_dir=trash_dir),
                "agy": AgyProvider(
                    base_dir=home / ".gemini" / "antigravity-cli", trash_dir=trash_dir, ls_address="", csrf_token=""
                ),
            },
            trash_dir=trash_dir,
        ),
        headers={"X-Requested-With": "agent-ctl"},
    )

    caps = {
        (s["provider"], s["id"]): s["capabilities"]
        for s in client.get("/api/sessions?include_temp=true").json()["sessions"]
    }
    assert "compact" in caps[("claude", idle)] and "compact" in caps[("agy", "agy-1")]
    assert "compact" not in caps[("gemini", "gem-uuid-1")]

    # Active sessions and gemini are refused without running anything
    assert client.post(f"/api/sessions/claude/{active}/compact").status_code == 409
    assert client.post("/api/sessions/gemini/gem-uuid-1/compact").status_code == 409
    assert calls == []

    rc = client.post(f"/api/sessions/claude/{idle}/compact")
    assert rc.status_code == 200 and rc.json()["compacted"] is True
    assert calls[-1] == (
        ["/bin/claude", "-p", "--safe-mode", "--resume", idle, "--tools", "", "--", "/compact"],
        project,
    )

    ra = client.post("/api/sessions/agy/agy-1/compact")
    assert ra.status_code == 200 and "--undo agy-1" in ra.json()["message"]
    assert calls[-1] == (["/bin/agy", "conversations", "compact", "--yes", "--", "agy-1"], None)

    # A claude run that adds no compact boundary is reported as not compacted
    monkeypatch.setattr(claude_mod, "run_cli_compact", lambda argv, cwd=None: (True, "Not enough messages to compact."))
    rn = client.post(f"/api/sessions/claude/{idle}/compact")
    assert rn.status_code == 409 and rn.json()["detail"] == "Not enough messages to compact."

    # Bulk: active claude and gemini are skipped with a reason, agy goes through
    bc = client.post(
        "/api/sessions/bulk-compact",
        json={
            "items": [
                {"provider": "claude", "id": active},
                {"provider": "gemini", "id": "gem-uuid-1"},
                {"provider": "agy", "id": "agy-1"},
            ]
        },
    ).json()
    assert bc["compacted_count"] == 1 and bc["failed_count"] == 2
    assert all(r["message"] for r in bc["results"])


def test_compact_refuses_sessions_outside_the_cli_home(tmp_path: Path, monkeypatch) -> None:
    from modules.agent_session_manager.providers import claude as claude_mod

    claude_dir, trash_dir = _seed_claude(tmp_path)
    ran = []
    monkeypatch.setattr(claude_mod, "resolve_cli", lambda name: f"/bin/{name}")
    monkeypatch.setattr(claude_mod, "run_cli_compact", lambda argv, cwd=None: ran.append(argv) or (True, ""))
    client = TestClient(
        create_app(
            providers={"claude": ClaudeProvider(base_dir=claude_dir, trash_dir=trash_dir)},
            trash_dir=trash_dir,
        ),
        headers={"X-Requested-With": "agent-ctl"},
    )
    res = client.post("/api/sessions/claude/11111111-1111-1111-1111-111111111111/compact")
    assert res.status_code == 409 and "~/.claude" in res.json()["detail"]
    assert ran == []


def test_security_hardening(tmp_path: Path) -> None:
    claude_dir, trash_dir = _seed_claude(tmp_path)
    agy_dir = _seed_agy(tmp_path)

    app = create_app(
        providers={
            "claude": ClaudeProvider(base_dir=claude_dir, trash_dir=trash_dir),
            "gemini": GeminiProvider(base_dir=_seed_gemini(tmp_path), trash_dir=trash_dir),
            "agy": AgyProvider(base_dir=agy_dir, trash_dir=trash_dir, ls_address="", csrf_token=""),
        },
        trash_dir=trash_dir,
    )
    raw_client = TestClient(app)
    authed_client = TestClient(app, headers={"X-Requested-With": "agent-ctl"})

    # 1. Security headers on GET /
    r_idx = raw_client.get("/")
    assert r_idx.status_code == 200
    assert r_idx.headers["x-frame-options"] == "DENY"
    assert r_idx.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" in r_idx.headers

    # 2. DNS rebinding blocked
    assert raw_client.get("/api/sessions", headers={"Host": "evil.com:8765"}).status_code == 403

    # 3. CSRF blocked (missing X-Requested-With or evil Origin)
    assert raw_client.delete("/api/sessions/claude/11111111-1111-1111-1111-111111111111").status_code == 403
    assert authed_client.delete("/api/trash", headers={"Origin": "https://evil.com"}).status_code == 403

    # 4. Path traversal & CLI flag injection blocked
    assert authed_client.get("/api/sessions/claude/..%2F..%2Fetc").status_code in (400, 404)
    assert authed_client.post("/api/trash/..%2Fetc/restore").status_code in (400, 404)
    assert authed_client.delete("/api/sessions/gemini/--delete-session").status_code == 400


def test_vibe_check_headers_and_disabled_docs(tmp_path: Path) -> None:
    claude_dir, trash_dir = _seed_claude(tmp_path)
    client = TestClient(
        create_app(
            providers={"claude": ClaudeProvider(base_dir=claude_dir, trash_dir=trash_dir)},
            trash_dir=trash_dir,
        )
    )
    root = client.get("/")
    assert root.status_code == 200
    csp = root.headers.get("content-security-policy", "")
    assert "base-uri 'self'" in csp
    assert "form-action 'self'" in csp
    assert root.headers.get("x-frame-options") == "DENY"
    assert root.headers.get("x-content-type-options") == "nosniff"
    assert root.headers.get("referrer-policy") == "no-referrer"
    for doc_path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(doc_path).status_code == 404


def test_ghost_filter_pins_tags_and_export(tmp_path: Path) -> None:
    claude_dir, trash_dir = _seed_claude(tmp_path)
    g_dir = _seed_gemini(tmp_path)

    # Seed a 0-message Gemini ghost startup session
    ghost = g_dir / "tmp" / "myrepo" / "chats" / "session-2026-12-06-ghost.jsonl"
    ghost.write_text(json.dumps({"sessionId": "ghost-0", "type": "user", "content": [{"text": "<session_context>startup</session_context>"}]}) + "\n", encoding="utf-8")

    client = TestClient(
        create_app(
            providers={
                "claude": ClaudeProvider(base_dir=claude_dir, trash_dir=trash_dir),
                "gemini": GeminiProvider(base_dir=g_dir, trash_dir=trash_dir),
            },
            trash_dir=trash_dir,
        ),
        headers={"X-Requested-With": "agent-ctl"},
    )

    # 1. 0-message ghost session is hidden unless include_temp=true
    ids_default = {s["id"] for s in client.get("/api/sessions").json()["sessions"]}
    assert "ghost-0" not in ids_default
    ids_temp = {s["id"] for s in client.get("/api/sessions?include_temp=true").json()["sessions"]}
    assert "ghost-0" in ids_temp

    # 2. Pin & tag idle Claude session -> pinned sorts first ahead of active Claude session
    patch_res = client.patch(
        "/api/sessions/claude/11111111-1111-1111-1111-111111111111",
        json={"pinned": True, "tags": ["auth", "release"]},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["pinned"] is True
    assert patch_res.json()["tags"] == ["auth", "release"]

    sessions = client.get("/api/sessions").json()["sessions"]
    assert sessions[0]["id"] == "11111111-1111-1111-1111-111111111111"

    # 3. Rename title, export .md & .json safely
    ren = client.patch(
        "/api/sessions/claude/11111111-1111-1111-1111-111111111111",
        json={"title": "Renamed Auth Session"},
    )
    assert ren.status_code == 200 and ren.json()["title"] == "Renamed Auth Session"

    md_exp = client.get("/api/sessions/claude/11111111-1111-1111-1111-111111111111/export?format=md")
    assert md_exp.status_code == 200
    assert "Renamed Auth Session" in md_exp.text
    assert md_exp.headers.get("x-content-type-options") == "nosniff"
    assert "attachment;" in md_exp.headers.get("content-disposition", "")

    json_exp = client.get("/api/sessions/claude/11111111-1111-1111-1111-111111111111/export?format=json")
    assert json_exp.status_code == 200
    assert json_exp.json()["title"] == "Renamed Auth Session"
    assert "attachment;" in json_exp.headers.get("content-disposition", "")


def test_plans_preview_linking_and_security(tmp_path: Path) -> None:
    claude_dir, trash_dir = _seed_claude(tmp_path)
    agy_dir = _seed_agy(tmp_path)

    # Seed agy plan + scratchpad + symlink leak attempt
    agy_brain = agy_dir / "brain"
    (agy_brain / "agy-1" / "plan.md").write_text("# Agy Plan\n\nStep 1\n", encoding="utf-8")
    (agy_brain / "agy-1" / "scratch").mkdir(parents=True, exist_ok=True)
    (agy_brain / "agy-1" / "scratch" / "notes.md").write_text("# Scratch Notes\n", encoding="utf-8")
    secret = tmp_path / "secret.md"
    secret.write_text("# Top Secret\n", encoding="utf-8")
    (agy_brain / "agy-1" / "leak.md").symlink_to(secret)
    (agy_brain / "agy-1" / "raw.txt").write_text("not markdown", encoding="utf-8")

    # Seed claude plan linked by slug in session jsonl
    c_plans = claude_dir / "plans"
    c_plans.mkdir(parents=True, exist_ok=True)
    (c_plans / "peppy-comet.md").write_text("# Peppy Comet Plan\n\nDetails\n", encoding="utf-8")
    c_file = claude_dir / "projects" / "-home-user-demo" / "11111111-1111-1111-1111-111111111111.jsonl"
    c_file.write_text(json.dumps({"slug": "peppy-comet", "type": "system"}) + "\n" + c_file.read_text(encoding="utf-8"), encoding="utf-8")

    client = TestClient(
        create_app(
            providers={
                "claude": ClaudeProvider(base_dir=claude_dir, trash_dir=trash_dir),
                "agy": AgyProvider(base_dir=agy_dir, trash_dir=trash_dir, ls_address="", csrf_token=""),
            },
            trash_dir=trash_dir,
            plan_roots={"agy": agy_brain, "claude": c_plans},
        )
    )

    # 1. List plans skips symlinks & non-.md files, links sessions properly
    plans = client.get("/api/plans").json()["plans"]
    names = {(p["provider"], p["filename"], p["session_id"]) for p in plans}
    assert ("agy", "plan.md", "agy-1") in names
    assert ("agy", "notes.md", "agy-1") in names
    assert ("claude", "peppy-comet.md", "11111111-1111-1111-1111-111111111111") in names
    assert not any(p["filename"] == "leak.md" for p in plans)
    assert not any(p["filename"] == "raw.txt" for p in plans)

    # 2. Session detail includes linked plans
    sess = client.get("/api/sessions/agy/agy-1").json()
    assert {p["filename"] for p in sess["extra"]["plans"]} == {"plan.md", "notes.md"}

    # 3. Read plan content safely
    p_res = client.get("/api/plans/agy/agy-1/plan.md")
    assert p_res.status_code == 200 and "# Agy Plan" in p_res.json()["content"]
    s_res = client.get("/api/plans/agy/agy-1__scratch/notes.md")
    assert s_res.status_code == 200 and "# Scratch Notes" in s_res.json()["content"]

    # 4. Security guards: symlink -> blocked (400/404), non-.md -> 400, bad scope -> 400
    assert client.get("/api/plans/agy/agy-1/leak.md").status_code in (400, 404)
    assert client.get("/api/plans/agy/agy-1/raw.txt").status_code == 400
    assert client.get("/api/plans/claude/badscope/peppy-comet.md").status_code == 400


def test_agy_deleted_orphan_does_not_reappear(tmp_path: Path) -> None:
    import sqlite3

    agy_dir = _seed_agy(tmp_path)
    provider = AgyProvider(base_dir=agy_dir, trash_dir=tmp_path / "trash", ls_address="", csrf_token="")
    assert any(s.id == "agy-1" for s in provider.list_sessions())

    # Simulate deleted conversation file while an orphaned row remains in SQLite
    (agy_dir / "conversations" / "agy-1.db").unlink()
    assert not any(s.id == "agy-1" for s in provider.list_sessions())

    # Verify delete_session also removes SQLite rows cleanly
    conn = sqlite3.connect(agy_dir / "conversation_summaries.db")
    assert conn.execute("SELECT COUNT(*) FROM conversation_summaries WHERE conversation_id = 'agy-1'").fetchone()[0] == 1
    conn.close()
    provider._delete_from_sqlite("agy-1")
    conn = sqlite3.connect(agy_dir / "conversation_summaries.db")
    assert conn.execute("SELECT COUNT(*) FROM conversation_summaries WHERE conversation_id = 'agy-1'").fetchone()[0] == 0
    conn.close()


def test_meta_concurrency_patch_summary_and_live_ghost_filter(tmp_path: Path, monkeypatch) -> None:
    import concurrent.futures
    from modules.agent_session_manager.services.meta import update_session_meta
    from core.fs_utils import read_json_dict

    meta_file = tmp_path / "session_meta.json"
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [
            pool.submit(update_session_meta, "claude", f"sess-{i}", pinned=True, tags=[f"t{i}"], meta_path=meta_file)
            for i in range(16)
        ]
        for f in futs:
            f.result()
    saved = read_json_dict(meta_file)
    assert len(saved) == 16

    claude_dir = _seed_claude(tmp_path)[0]
    providers = {
        "claude": ClaudeProvider(base_dir=claude_dir, trash_dir=tmp_path / "trash"),
    }
    client = TestClient(
        create_app(providers=providers, trash_dir=tmp_path / "trash"),
        headers={"X-Requested-With": "agent-ctl"},
    )
    # PATCH metadata must not invoke full get_session transcript parsing
    def _boom(_sid):
        raise AssertionError("get_session should not be called for metadata PATCH")

    sid = providers["claude"].list_sessions(include_temp=True)[0].id
    with monkeypatch.context() as mp:
        mp.setattr(providers["claude"], "get_session", _boom)
        patch_res = client.patch(
            f"/api/sessions/claude/{sid}",
            json={"title": "Renamed Fast"},
            headers={"X-Requested-With": "agent-ctl"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["title"] == "Renamed Fast"

    # GET /api/live must exclude 0-message ghost sessions
    live_res = client.get("/api/live")
    assert live_res.status_code == 200
    assert all(a["message_count"] > 0 for a in live_res.json()["agents"])


def test_rename_persists_to_native_session_files(tmp_path: Path) -> None:
    claude_dir, trash_dir = _seed_claude(tmp_path)
    gemini_dir = _seed_gemini(tmp_path)
    app = create_app(
        providers={
            "claude": ClaudeProvider(base_dir=claude_dir, trash_dir=trash_dir),
            "gemini": GeminiProvider(base_dir=gemini_dir, trash_dir=trash_dir),
            "agy": AgyProvider(base_dir=tmp_path / "agy-empty", trash_dir=trash_dir),
        },
        trash_dir=trash_dir,
    )
    client = TestClient(app, headers={"X-Requested-With": "agent-ctl"})

    # Rename Claude session -> writes custom-title record into the .jsonl file
    c_sid = "11111111-1111-1111-1111-111111111111"
    r1 = client.patch(f"/api/sessions/claude/{c_sid}", json={"title": "Native Claude Name"})
    assert r1.status_code == 200 and r1.json()["title"] == "Native Claude Name"
    c_jsonl = next((claude_dir / "projects").rglob(f"{c_sid}.jsonl"))
    assert '"customTitle": "Native Claude Name"' in c_jsonl.read_text(encoding="utf-8")

    # Rename Gemini session -> writes $set.summary record into the .jsonl file
    g_res = client.get("/api/sessions?provider=gemini")
    assert g_res.status_code == 200 and g_res.json()["sessions"]
    g_sid = g_res.json()["sessions"][0]["id"]
    r2 = client.patch(f"/api/sessions/gemini/{g_sid}", json={"title": "Native Gemini Name"})
    assert r2.status_code == 200 and r2.json()["title"] == "Native Gemini Name"
    fresh_gemini = GeminiProvider(base_dir=gemini_dir, trash_dir=trash_dir)
    assert fresh_gemini.get_summary(g_sid).title == "Native Gemini Name"


class _FakeAgyRpc:
    """Records ConversationService calls and answers like a running language server."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, method: str, payload: dict) -> dict | None:
        self.calls.append(method)
        if method == "ListConversations":
            return {"conversations": [{"id": "agy-1", "annotations": {"title": "Refactor widget"}, "state": {}}]}
        if method == "DeleteConversation":
            return {}
        return None


def test_agy_trash_with_language_server_keeps_a_copy_and_restores(tmp_path: Path, monkeypatch) -> None:
    from modules.agent_session_manager.services.trash import list_trash, restore_from_trash

    agy_dir = _seed_agy(tmp_path)
    trash_dir = tmp_path / "trash"
    provider = AgyProvider(base_dir=agy_dir, trash_dir=trash_dir, ls_address="127.0.0.1:1", csrf_token="t")
    rpc = _FakeAgyRpc()
    monkeypatch.setattr(provider, "_rpc_call", rpc)
    assert [s.id for s in provider.list_sessions()] == ["agy-1"]

    res = provider.delete_session("agy-1", permanent=False)

    assert res.mode == "trash"
    assert "DeleteConversation" not in rpc.calls
    assert not (agy_dir / "conversations" / "agy-1.db").exists()
    assert provider.list_sessions() == [], "a trashed session must not be listed even if the server still knows it"
    with sqlite3.connect(agy_dir / "conversation_summaries.db") as conn:
        assert (
            conn.execute("SELECT COUNT(*) FROM conversation_summaries WHERE conversation_id = 'agy-1'").fetchone()[0]
            == 1
        )

    items = list_trash(trash_dir)
    assert len(items) == 1
    restore_from_trash(items[0]["trash_id"], trash_dir, allowed_roots=[agy_dir])
    assert (agy_dir / "conversations" / "agy-1.db").is_file()
    assert [s.id for s in provider.list_sessions()] == ["agy-1"]
    assert [s.id for s in provider._list_from_sqlite(include_archived=False)] == ["agy-1"]


def test_agy_permanent_delete_uses_language_server(tmp_path: Path, monkeypatch) -> None:
    agy_dir = _seed_agy(tmp_path)
    provider = AgyProvider(
        base_dir=agy_dir,
        trash_dir=tmp_path / "trash",
        ls_address="127.0.0.1:1",
        csrf_token="t",
    )
    rpc = _FakeAgyRpc()
    monkeypatch.setattr(provider, "_rpc_call", rpc)

    res = provider.delete_session("agy-1", permanent=True)

    assert res.mode == "permanent"
    assert "DeleteConversation" in rpc.calls


def test_agy_rpc_pagination_and_missing_message_count(tmp_path: Path, monkeypatch) -> None:
    agy_dir = tmp_path / "agy"
    (agy_dir / "conversations").mkdir(parents=True)
    for cid in ("agy-p1", "agy-p2"):
        (agy_dir / "conversations" / f"{cid}.db").write_bytes(b"sqlite")

    provider = AgyProvider(
        base_dir=agy_dir,
        trash_dir=tmp_path / "trash",
        ls_address="127.0.0.1:1",
        csrf_token="t",
    )

    pages_seen: list[str] = []

    def _paged_rpc(method: str, payload: dict) -> dict | None:
        assert method == "ListConversations"
        token = payload.get("pageToken", "")
        pages_seen.append(token)
        if not token:
            return {
                "conversations": [{"id": "agy-p1", "annotations": {"title": "Page 1"}, "state": {}}],
                "nextPageToken": "tok-2",
            }
        return {
            "conversations": [{"id": "agy-p2", "annotations": {"title": "Page 2"}, "state": {}}],
            "nextPageToken": "",
        }

    monkeypatch.setattr(provider, "_rpc_call", _paged_rpc)
    sessions = provider.list_sessions()
    assert pages_seen == ["", "tok-2"]
    assert [s.id for s in sessions] == ["agy-p1", "agy-p2"]
    assert all(s.message_count is None for s in sessions)


def test_claude_reads_hyphenated_project_path_from_cwd(tmp_path: Path) -> None:
    claude_dir = tmp_path / "claude"
    proj_dir = claude_dir / "projects" / "-home-odoo-Workspace-ai-agent-session-manager"
    proj_dir.mkdir(parents=True)
    sid = "sess-hyphen"
    (proj_dir / f"{sid}.jsonl").write_text(
        json.dumps(
            {
                "type": "user",
                "cwd": "/home/odoo/Workspace/ai/agent-session-manager",
                "timestamp": "2026-12-07T10:00:00Z",
                "message": {"role": "user", "content": "Hello"},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    provider = ClaudeProvider(base_dir=claude_dir, trash_dir=tmp_path / "trash")
    sessions = provider.list_sessions()
    assert len(sessions) == 1
    assert sessions[0].project_path == "/home/odoo/Workspace/ai/agent-session-manager"
    assert sessions[0].project == "agent-session-manager"
    assert "/home/odoo/Workspace/ai/agent-session-manager" in sessions[0].resume_command


def test_trash_restore_refuses_to_overwrite_and_paths_outside_roots(tmp_path: Path) -> None:
    from modules.agent_session_manager.services.trash import move_paths_to_trash, restore_from_trash

    root = tmp_path / "provider"
    session = root / "projects" / "p" / "s1.jsonl"
    session.parent.mkdir(parents=True)
    session.write_text("old", encoding="utf-8")
    sidecar = root / "projects" / "p" / "s1"
    sidecar.mkdir()
    trash_dir = tmp_path / "trash"
    _, dest = move_paths_to_trash("claude", "s1", [session, sidecar], trash_root=trash_dir)

    session.write_text("newer", encoding="utf-8")
    with pytest.raises(FileExistsError):
        restore_from_trash(dest.name, trash_dir, allowed_roots=[root])
    assert session.read_text(encoding="utf-8") == "newer"
    assert not sidecar.exists(), "nothing may move when one entry conflicts"
    assert dest.is_dir(), "the trash entry stays when the restore is refused"

    with pytest.raises(ValueError, match="outside"):
        restore_from_trash(dest.name, trash_dir, allowed_roots=[tmp_path / "elsewhere"])

    session.unlink()
    res = restore_from_trash(dest.name, trash_dir, allowed_roots=[root])
    assert res["restored_paths"] == 2
    assert session.read_text(encoding="utf-8") == "old"
    assert not dest.exists()


def test_bulk_delete_checks_every_item_before_deleting(env: tuple[TestClient, Path]) -> None:
    client, _ = env
    before = {s["id"] for s in client.get("/api/sessions").json()["sessions"]}
    assert "gem-uuid-1" in before
    res = client.post(
        "/api/sessions/bulk-delete",
        json={
            "items": [{"provider": "gemini", "id": "gem-uuid-1"}, {"provider": "claude", "id": "../escape"}],
            "permanent": False,
        },
    )
    assert res.status_code == 400
    after = {s["id"] for s in client.get("/api/sessions").json()["sessions"]}
    assert after == before, "a rejected batch must not have deleted the items before the bad one"


def test_purging_agy_trash_drops_its_index_rows(tmp_path: Path) -> None:
    agy_dir = _seed_agy(tmp_path)
    trash_dir = tmp_path / "trash"
    app = create_app(
        providers={"agy": AgyProvider(base_dir=agy_dir, trash_dir=trash_dir, ls_address="", csrf_token="")},
        trash_dir=trash_dir,
    )
    client = TestClient(app, headers={"X-Requested-With": "kush-ui"})

    def rows() -> int:
        with sqlite3.connect(agy_dir / "conversation_summaries.db") as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM conversation_summaries WHERE conversation_id = 'agy-1'"
            ).fetchone()[0]

    assert client.delete("/api/sessions/agy/agy-1").status_code == 200
    assert rows() == 1, "trash keeps the rows so a restore works"
    tid = client.get("/api/trash").json()["items"][0]["trash_id"]
    assert client.delete(f"/api/trash/{tid}").status_code == 200
    assert rows() == 0


def test_agy_hides_child_subagents_unless_include_temp(tmp_path: Path, monkeypatch) -> None:
    agy_dir = _seed_agy(tmp_path)
    sub_id = "subagent-1234-5678"
    (agy_dir / "conversations" / f"{sub_id}.db").write_bytes(b"sqlite-sub")
    with sqlite3.connect(agy_dir / "conversation_summaries.db") as conn:
        conn.execute("ALTER TABLE conversation_summaries ADD COLUMN parent_conversation_id TEXT DEFAULT ''")
        conn.execute("ALTER TABLE conversation_summaries ADD COLUMN nesting_depth INTEGER DEFAULT 0")
        conn.execute("ALTER TABLE conversation_summaries ADD COLUMN agent_name TEXT DEFAULT ''")
        conn.execute(
            """
            INSERT INTO conversation_summaries (
                conversation_id, title, preview, step_count, last_modified_time,
                workspace_uris, status, not_fully_idle, killed,
                parent_conversation_id, nesting_depth, agent_name
            ) VALUES (?, '', '', 15, '2026-12-08T12:00:00Z', '["file:///home/odoo/Workspace"]', 'IDLE', 0, 0, 'agy-1', 1, 'research')
            """,
            (sub_id,),
        )

    provider = AgyProvider(base_dir=agy_dir, trash_dir=tmp_path / "trash", ls_address="", csrf_token="")
    assert [s.id for s in provider.list_sessions(include_temp=False)] == ["agy-1"]
    temp_items = {s.id: s for s in provider.list_sessions(include_temp=True)}
    assert sub_id in temp_items
    assert temp_items[sub_id].title == "[research] subagent"

    # Also verify RPC listing path hides subagent unless include_temp=True
    rpc_payload = {
        "conversations": [
            {"id": "agy-1", "metadata": {"projectId": "Workspace", "createTime": ""}, "annotations": {"title": "Main"}, "state": {"updateTime": ""}},
            {"id": sub_id, "metadata": {"projectId": "Workspace", "createTime": ""}, "annotations": {}, "state": {"updateTime": ""}},
        ]
    }
    provider._ls_address = "127.0.0.1:1"
    monkeypatch.setattr(provider, "_rpc_call", lambda method, payload: rpc_payload if method == "ListConversations" else {})
    assert [s.id for s in provider.list_sessions(include_temp=False)] == ["agy-1"]
    rpc_temp = {s.id: s for s in provider.list_sessions(include_temp=True)}
    assert sub_id in rpc_temp and rpc_temp[sub_id].title == "[research] subagent"
