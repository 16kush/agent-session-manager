"""Tests for tools/review_hook.py: which changes it records, and how it edits Claude Code's settings."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from fastapi.testclient import TestClient
import pytest

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "tools"))
import review_hook  # noqa: E402

from core.app import create_app  # noqa: E402
from core.workspace import own_reviews_dir  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ASM_WORKSPACE_DIR", str(tmp_path / "code"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "A"), monkeypatch.setenv("GIT_AUTHOR_EMAIL", "a@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "A"), monkeypatch.setenv("GIT_COMMITTER_EMAIL", "a@example.invalid")
    monkeypatch.setattr(review_hook.shutil, "which", lambda _name: None)  # no notification
    repo = tmp_path / "code" / "shop"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.py").write_text("one\n")
    (repo / "b.py").write_text("b\n")
    _git(repo, "add", "."), _git(repo, "commit", "-qm", "start")
    return repo


class Chat:
    def __init__(self, cwd: Path, sid: str = "abcd1234-ef") -> None:
        self.cwd, self.sid, self.count = cwd, sid, 0

    def _call(self, action: str, **data) -> None:
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": self.sid, "cwd": str(self.cwd), **data})))
            assert review_hook.main([action]) == 0

    def edit(self, path: Path, text: str) -> None:
        self._call("track", hook_event_name="PreToolUse", tool_name="Edit", tool_input={"file_path": str(path)})
        path.write_text(text)

    def bash(self, run, command: str = "make") -> None:
        self.count += 1
        given = {"tool_name": "Bash", "tool_use_id": str(self.count), "tool_input": {"command": command}}
        self._call("track", hook_event_name="PreToolUse", **given)
        run()
        self._call("track", hook_event_name="PostToolUse", **given)

    def finish(self, **data) -> list[dict]:
        self._call("finish", hook_event_name="Stop", **data)
        return [json.loads(p.read_text()) for p in sorted(own_reviews_dir().glob("*.json"))]


def test_records_edits_and_leaves_out_what_was_changed_before_or_by_others(repo: Path):
    (repo / "a.py").write_text("one\nmine before\n")
    chat = Chat(repo)
    chat.edit(repo / "a.py", "one\nmine before\nclaude\n")
    (repo / "b.py").write_text("somebody else\n")
    review = chat.finish()[0]
    part = review["parts"][0]
    assert (part["repo"], part["branch"], part["files"], part["uncommitted"]) == ("shop", "main", 1, True)
    assert "+claude" in part["patch"] and "+mine before" not in part["patch"]
    assert "somebody else" not in part["patch"] and review["skipped"] == 1
    assert not list((own_reviews_dir() / ".turns").iterdir())


def test_records_files_and_commits_of_a_command(repo: Path):
    def work():
        (repo / "new.py").write_text("new\n")
        _git(repo, "add", "."), _git(repo, "commit", "-qm", "add new")
        (repo / "b.py").unlink()

    chat = Chat(repo)
    chat.bash(work)
    part = chat.finish()[0]["parts"][0]
    assert part["files"] == 2 and "+new" in part["patch"] and "-b" in part["patch"]
    assert [c.split(" ", 1)[1] for c in part["commits"]] == ["add new"]


def test_a_command_can_name_another_repository_but_not_one_outside_the_code_folder(repo: Path, tmp_path: Path):
    outside = tmp_path / "private"
    for folder in (repo.parent / "api", outside):
        folder.mkdir()
        _git(folder, "init", "-q")

    def work():
        (repo.parent / "api" / "x.py").write_text("x\n")
        (outside / "x.py").write_text("x\n")

    chat = Chat(repo)
    chat.bash(work, f"touch {repo.parent}/api/x.py {outside}/x.py")
    chat.edit(outside / "y.py", "y\n")
    assert [p["repo"] for p in chat.finish()[0]["parts"]] == ["api"], "a repository without a commit works too"


def test_secrets_stay_out(repo: Path):
    chat = Chat(repo)
    chat.edit(repo / ".env", "NAME=hideme\n")
    chat.edit(repo / "server.key", "hideme\n")
    chat.edit(repo / "a.py", "two\n")
    review = chat.finish()[0]
    assert review["parts"][0]["files"] == 1 and "hideme" not in json.dumps(review)
    assert next(own_reviews_dir().glob("*.json")).stat().st_mode & 0o077 == 0


def test_nothing_changed_saves_nothing_and_bad_input_never_fails(repo: Path, monkeypatch, capsys):
    chat = Chat(repo)
    chat.bash(lambda: None)
    assert chat.finish() == []
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert review_hook.main(["track"]) == 0


def test_the_page_shows_the_review_with_what_was_asked(repo: Path, tmp_path: Path):
    transcript = tmp_path / "chat.jsonl"
    entries = [
        {"type": "user", "message": {"content": "Older"}},
        {"type": "user", "origin": {"kind": "human"}, "message": {"content": "Rename it <system-reminder>x</system-reminder>please"}},
        {"type": "user", "isMeta": True, "message": {"content": "meta"}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "out"}]}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Renamed."}]}},
    ]
    transcript.write_text("\n".join(json.dumps(e) for e in entries))
    chat = Chat(repo)
    chat.edit(repo / "a.py", "two\n")
    review = chat.finish(transcript_path=str(transcript))[0]
    assert (review["question"], review["summary"]) == ("Rename it please", "Renamed.")
    client = TestClient(create_app(enabled_modules={"review"}))
    listed = client.get("/api/reviews").json()
    assert [r["id"] for r in listed["reviews"]] == [review["id"]]
    assert client.get(f"/api/reviews/{review['id']}").json()["parts"][0]["files_shown"][0]["path"] == "a.py"


def test_old_reviews_are_removed(repo: Path):
    own_reviews_dir().mkdir(parents=True)
    old = own_reviews_dir() / "20200101-000000-abc.json"
    old.write_text("{}")
    os.utime(old, (time.time() - 40 * 86400,) * 2)
    chat = Chat(repo)
    chat.edit(repo / "a.py", "two\n")
    assert len(chat.finish()) == 1


# ------------------------------------------------------------------ Claude Code's settings

MINE = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}], "PreToolUse": []}}


def _settings(tmp_path: Path) -> Path:
    path = tmp_path / "home" / ".claude" / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _installed() -> bool:
    return TestClient(create_app(enabled_modules={"review"})).get("/api/reviews").json()["hooks_installed"]


def test_install_keeps_what_is_there_and_uninstall_brings_it_back(repo: Path, tmp_path: Path, capsys):
    path = _settings(tmp_path)
    path.write_text(json.dumps(MINE))
    assert _installed() is False
    review_hook.install(yes=True)
    now = json.loads(path.read_text())
    assert now["model"] == "opus" and now["hooks"]["Stop"][0] == MINE["hooks"]["Stop"][0]
    assert set(now["hooks"]) == {"PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop"}
    assert _installed() is True
    [copy] = path.parent.glob("settings.json.before-*")
    assert json.loads(copy.read_text()) == MINE

    review_hook.install(yes=True)
    assert json.loads(path.read_text()) == now and "already there" in capsys.readouterr().out
    review_hook.uninstall(yes=True)
    left = json.loads(path.read_text())
    assert left["hooks"] == {"Stop": MINE["hooks"]["Stop"]} and _installed() is False


def test_install_asks_first(repo: Path, tmp_path: Path, monkeypatch):
    path = _settings(tmp_path)
    with pytest.raises(SystemExit, match="terminal"):
        monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
        review_hook.install()
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _q: "")
    review_hook.install()
    assert not path.exists()


@pytest.mark.parametrize("text", ["{broken", "[]", '{"hooks": []}'])
def test_install_refuses_settings_it_does_not_understand(repo: Path, tmp_path: Path, text: str):
    path = _settings(tmp_path)
    path.write_text(text)
    with pytest.raises(SystemExit):
        review_hook.install(yes=True)
    assert path.read_text() == text


def test_install_leaves_a_workspace_alone_that_writes_its_own(repo: Path, tmp_path: Path):
    (repo.parent / "ai" / "work" / "reviews").mkdir(parents=True)
    with pytest.raises(SystemExit, match="already writes"):
        review_hook.install(yes=True)
    assert not _settings(tmp_path).exists() and _installed() is True


def test_the_installed_command_runs_from_anywhere(repo: Path, tmp_path: Path):
    command = review_hook.our_hooks()["PreToolUse"]["hooks"][0]["command"]
    data = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": str(repo / "a.py")}}
    done = subprocess.run(command, shell=True, input=json.dumps(data), capture_output=True, text=True, cwd=tmp_path)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert (own_reviews_dir() / ".turns" / "s1" / "log.jsonl").exists()
