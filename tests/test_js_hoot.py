from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


def test_js_hoot_ui_suite() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not found")
    repo_root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        [node, str(repo_root / "tests" / "js" / "ui.test.mjs")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "0 failed" in proc.stdout


def test_js_hoot_kit_suite() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not found")
    repo_root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        [node, str(repo_root / "tests" / "js" / "kit.test.mjs")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "0 failed" in proc.stdout
