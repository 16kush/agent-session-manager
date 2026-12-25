"""The person's own settings: environment variables, the config folder and `config.json`."""

from __future__ import annotations

import getpass
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from core.store import JsonStore

APP_TITLE = "Agent Session Manager"
CONFIG_NAME = "agent-session-manager"
OLD_CONFIG_NAME = "kush-ui-tool"
MAX_NAME_LEN = 40


def env_setting(name: str) -> str:
    """Return `ASM_<name>` from the environment, or the older `KUSH_<name>`."""
    for prefix in ("ASM_", "KUSH_"):
        value = os.environ.get(prefix + name, "").strip()
        if value:
            return value
    return ""


def config_dir(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".config" / CONFIG_NAME


def migrate_old_config(home: Path | None = None) -> list[str]:
    """Copy files of the old config folder that the new one lacks. The old folder is left as it is."""
    new = config_dir(home)
    old = new.parent / OLD_CONFIG_NAME
    copied: list[str] = []
    if not old.is_dir():
        return copied
    for path in sorted(old.glob("*.json")):
        target = new / path.name
        if target.exists() or not path.is_file():
            continue
        try:
            new.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        except OSError:
            continue
        copied.append(path.name)
    return copied


def _store(home: Path | None = None) -> JsonStore:
    return JsonStore(config_dir(home) / "config.json", {})


def load_settings(home: Path | None = None) -> dict[str, Any]:
    """Return `config.json`, or `{}` when it is missing or unreadable."""
    try:
        return _store(home).read()
    except (OSError, RuntimeError):
        return {}


def save_settings(values: dict[str, Any], home: Path | None = None) -> dict[str, Any]:
    """Merge `values` into `config.json`; keys this app doesn't know stay."""
    data, _ = _store(home).mutate(lambda current: current.update(values))
    return data


def _git_name() -> str:
    try:
        done = subprocess.run(["git", "config", "--global", "user.name"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip()


def _account_name() -> str:
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
    except (ImportError, KeyError):
        return ""


def _login_name() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return ""


def default_owner() -> str:
    """First name of the person using this computer: git name, account's full name, then login."""
    words = (_git_name() or _account_name() or _login_name()).split()
    return words[0][:1].upper() + words[0][1:MAX_NAME_LEN] if words else ""


def owner_name(home: Path | None = None) -> str:
    """The name shown in the sidebar: the one the person chose, else a default."""
    chosen = load_settings(home).get("name")
    return chosen.strip()[:MAX_NAME_LEN] if isinstance(chosen, str) and chosen.strip() else default_owner()
