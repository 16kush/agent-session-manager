"""Tests for core/settings.py: environment names, the config folder and the person's name."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from core import settings
from core.app import create_app
from core.workspace import workspace_root


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def test_env_setting_prefers_the_new_name_and_still_reads_the_old_one(monkeypatch):
    monkeypatch.setenv("KUSH_SNIPPETS_FILE", "/old.json")
    assert settings.env_setting("SNIPPETS_FILE") == "/old.json"
    monkeypatch.setenv("ASM_SNIPPETS_FILE", "/new.json")
    assert settings.env_setting("SNIPPETS_FILE") == "/new.json"


def test_old_config_is_copied_once_and_left_in_place(home: Path):
    old = home / ".config" / "kush-ui-tool"
    old.mkdir(parents=True)
    (old / "odoo_versions.json").write_text('{"versions": []}')
    (old / "snippets.json").write_text('"old"')
    new = settings.config_dir()
    new.mkdir(parents=True)
    (new / "snippets.json").write_text('"mine"')

    assert settings.migrate_old_config() == ["odoo_versions.json"]
    assert (new / "odoo_versions.json").read_text() == '{"versions": []}'
    assert (new / "snippets.json").read_text() == '"mine"'
    assert (old / "odoo_versions.json").exists()
    assert settings.migrate_old_config() == []


def test_workspace_from_env_then_setting_then_default(home: Path, monkeypatch):
    monkeypatch.delenv("ASM_WORKSPACE_DIR", raising=False)
    assert workspace_root() == (home / "Workspace").resolve()
    settings.save_settings({"workspace": str(home / "code")})
    assert workspace_root() == (home / "code").resolve()
    monkeypatch.setenv("ASM_WORKSPACE_DIR", str(home / "env"))
    assert workspace_root() == (home / "env").resolve()


def test_owner_name_is_served_and_unknown_settings_stay(home: Path, monkeypatch):
    monkeypatch.setattr(settings, "_git_name", lambda: "")
    monkeypatch.setattr(settings, "_account_name", lambda: "priya Nair")
    assert settings.owner_name() == "Priya"
    path = settings.config_dir() / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"disabled_modules": ["snippets"], "later": 1}))
    settings.save_settings({"name": "Priya N"})
    assert json.loads(path.read_text()) == {"disabled_modules": ["snippets"], "later": 1, "name": "Priya N"}
    with TestClient(create_app(modules=[])) as client:
        assert client.get("/api/modules").json()["owner"] == "Priya N"


def test_an_unreadable_config_does_not_stop_the_app(home: Path):
    path = settings.config_dir() / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text("{broken")
    assert settings.load_settings() == {}
    with pytest.raises(RuntimeError):
        settings.save_settings({"name": "x"})
    assert path.read_text() == "{broken"
