"""Shared filesystem, JSON, git, and id validation helpers."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def validate_safe_id(value: str, field: str = "id") -> str:
    """Validate an identifier used in filesystem paths (no slashes, '..' or hidden prefixes)."""
    if not SAFE_ID_RE.match(value) or ".." in value:
        raise ValueError(f"Invalid {field}: {value!r}")
    return value


def read_json_dict(path: Path) -> dict[str, Any]:
    """Read a JSON object from `path`, returning `{}` on missing or invalid files."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_json(path: Path, data: Any) -> None:
    """Atomically write `data` as formatted UTF-8 JSON, creating parent directories if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2))
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def run_git(
    args: list[str],
    cwd: Path | None = None,
    timeout: int = 45,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a non-interactive git command with optional `-C cwd`."""
    cmd = ["git"]
    if cwd is not None:
        cmd.extend(["-C", str(cwd)])
    cmd.extend(args)
    return subprocess.run(cmd, capture_output=True, text=True, env=GIT_ENV, timeout=timeout, check=check)
