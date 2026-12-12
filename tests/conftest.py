"""Test isolation: run the whole suite against a throwaway HOME.

Many modules resolve paths from `Path.home()` at import time, so HOME must be swapped
here, before any test module (and through it, any app module) is imported. Subprocesses
(git, node, git-helper.sh) inherit the fake HOME through the environment.

An audit hook records any open/listdir/scandir/rename/remove under the real user's
agent and config folders; the session fails if anything touched them.
"""

from __future__ import annotations

import atexit
import os
from pathlib import Path
import shutil
import sys
import tempfile

import pytest

REAL_HOME = Path(os.path.expanduser("~")).resolve()
FAKE_HOME = Path(tempfile.mkdtemp(prefix="asm-test-home-")).resolve()
GUARDED_DIRS = tuple(
    str(REAL_HOME / sub) for sub in (".claude", ".gemini", ".config", ".local/share", ".cache/agent-session-manager")
)
_AUDIT_EVENTS = {
    "open",
    "os.listdir",
    "os.scandir",
    "os.rename",
    "os.replace",
    "os.remove",
    "os.rmdir",
    "os.mkdir",
    "shutil.rmtree",
}
_touched: list[str] = []


def _audit(event: str, args: tuple) -> None:
    if event not in _AUDIT_EVENTS or not args:
        return
    raw = args[0]
    if isinstance(raw, int) or raw is None:
        return
    try:
        path = os.fsdecode(raw)
    except TypeError:
        return
    if path.startswith(GUARDED_DIRS):
        _touched.append(f"{event} {path}")


os.environ["HOME"] = str(FAKE_HOME)
for _var in (
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
    "ANTIGRAVITY_LS_ADDRESS",
    "ANTIGRAVITY_CSRF_TOKEN",
):
    os.environ.pop(_var, None)
(FAKE_HOME / ".gitconfig").write_text(
    "[user]\n\tname = ASM Test\n\temail = asm-test@example.invalid\n[init]\n\tdefaultBranch = main\n",
    encoding="utf-8",
)
assert Path.home().resolve() == FAKE_HOME
sys.addaudithook(_audit)
atexit.register(shutil.rmtree, FAKE_HOME, ignore_errors=True)


@pytest.fixture
def fake_home() -> Path:
    """The throwaway HOME the whole session runs in."""
    return FAKE_HOME


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if _touched:
        unique = sorted(set(_touched))
        sys.stderr.write("\nTests touched the real HOME:\n  " + "\n  ".join(unique[:50]) + "\n")
        session.exitstatus = 1
