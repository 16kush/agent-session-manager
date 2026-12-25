"""Tests for the first-run page: what it suggests, what it refuses, and that saving loads the modules."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from core import findings, setup
from core.app import ConsoleApp
from core.settings import config_dir

HEADERS = {"X-Requested-With": "agent-ctl"}


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """A home with one git repository in ~/code and Claude used once; no other tool on PATH."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("WORKSPACE_DIR", "MODULES", "DISABLED_MODULES"):
        monkeypatch.delenv(f"ASM_{name}", raising=False)
    monkeypatch.setattr(findings.shutil, "which", lambda _name: None)
    (tmp_path / "code" / "shop" / ".git").mkdir(parents=True)
    (tmp_path / "Workspace").mkdir()
    (tmp_path / ".claude").mkdir()
    return tmp_path


def _on(data: dict) -> set[str]:
    return {m["id"] for m in data["modules"] if m["on"]}


def test_first_run_suggests_what_is_there_and_saving_loads_it(home: Path):
    with TestClient(ConsoleApp(), headers=HEADERS) as client:
        start = client.get("/api/modules").json()
        assert start["setup_needed"] is True and start["modules"] == []
        assert not list(config_dir(home).glob("*")), "nothing is written before the person chose"

        data = client.get("/api/setup").json()
        assert data["first_run"] is True
        assert data["workspace"] == str(home / "code")
        assert {"agent_session_manager", "git_manager", "review", "snippets"} <= _on(data)
        assert "ports_monitor" not in _on(data)
        ports = next(m for m in data["modules"] if m["id"] == "ports_monitor")
        assert ports["missing"] and ports["about"]

        saved = client.post("/api/setup", json={"name": " Priya ", "workspace": "~/code", "modules": ["git_manager", "snippets"]})
        assert saved.status_code == 200
        after = client.get("/api/modules").json()
        assert after["setup_needed"] is False and after["owner"] == "Priya"
        assert {m["id"] for m in after["modules"]} == {"git_manager", "snippets"}
        assert [r["name"] for r in client.get("/api/git/repos").json()["repos"]] == ["shop"]
        assert _on(client.get("/api/setup").json()) == {"git_manager", "snippets"}


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"name": ""}, "name"),
        ({"name": "x" * 41}, "name"),
        ({"name": ["x"]}, "name"),
        ({"workspace": "~/nowhere"}, "no folder"),
        ({"workspace": "code"}, "whole path"),
        ({"workspace": "/tmp\x00"}, "folder"),
        ({"modules": []}, "module"),
        ({"modules": ["../core"]}, "module"),
        ({"modules": "git_manager"}, "module"),
    ],
)
def test_wrong_input_is_refused_and_nothing_saved(home: Path, change: dict, said: str):
    client = TestClient(ConsoleApp(), headers=HEADERS)
    answer = client.post("/api/setup", json={"name": "Priya", "workspace": "~/code", "modules": ["snippets"], **change})
    assert answer.status_code == 400 and said in answer.json()["detail"]
    assert not (config_dir(home) / "config.json").exists()


def test_what_the_environment_sets_is_not_saved(home: Path, monkeypatch):
    monkeypatch.setenv("KUSH_WORKSPACE_DIR", str(home / "nowhere"))
    monkeypatch.setenv("ASM_MODULES", "snippets")
    client = TestClient(ConsoleApp(), headers=HEADERS)
    assert client.get("/api/setup").json()["fixed"] == {"workspace": True, "modules": True}
    assert client.post("/api/setup", json={"name": "Priya"}).status_code == 200
    assert json.loads((config_dir(home) / "config.json").read_text()) == {"name": "Priya"}


def test_saving_needs_the_csrf_header(home: Path):
    assert TestClient(ConsoleApp()).post("/api/setup", json={}).status_code == 403


def test_a_broken_config_is_not_overwritten(home: Path):
    path = config_dir(home) / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text("{broken")
    client = TestClient(ConsoleApp(), headers=HEADERS)
    answer = client.post("/api/setup", json={"name": "Priya", "workspace": "~/code", "modules": ["snippets"]})
    assert answer.status_code == 409 and "config.json" in answer.json()["detail"]
    assert path.read_text() == "{broken"


def test_people_who_used_it_before_skip_the_first_run_page(home: Path):
    old = home / ".config" / "kush-ui-tool"
    old.mkdir(parents=True)
    assert setup.setup_needed() is False
    assert TestClient(ConsoleApp()).get("/api/modules").json()["modules"]


def test_shutdown_reaches_modules_that_were_switched_off(home: Path):
    stopped = []
    console = ConsoleApp()
    console._apps[-1].state.shutdown = lambda: stopped.append("first")
    with TestClient(console):
        console.rebuild()
        console._apps[-1].state.shutdown = lambda: stopped.append("second")
    assert stopped == ["first", "second"]
