"""Tests for run.sh and tools/launch.py: what a first start says and how it treats a used port."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading

import pytest

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "tools"))
import launch  # noqa: E402


@pytest.fixture
def serve():
    servers = []

    def _serve(body: bytes) -> int:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_port

    yield _serve
    for server in servers:
        server.shutdown()
        server.server_close()


def test_port_state(serve):
    assert launch.port_state(serve(b'{"modules": []}')) == "ours"
    assert launch.port_state(serve(b"<html>")) == "other"
    assert launch.port_state(serve(b"[1]")) == "other"
    port = serve(b"")
    assert launch.port_state(port) == "other"


def _run(folder: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(folder / "run.sh"), *args], capture_output=True, text=True, timeout=30, env={**os.environ, **env}
    )


def test_run_explains_a_python_that_is_missing_or_too_old(tmp_path: Path):
    shutil.copy(APP / "run.sh", tmp_path)
    old = tmp_path / "python3"
    old.write_text("#!/bin/sh\nexit 1\n")
    old.chmod(0o755)
    done = _run(tmp_path, ASM_PYTHON=str(old))
    assert done.returncode == 1 and "3.11" in done.stderr
    assert not (tmp_path / "venv").exists()


def test_run_refuses_an_unknown_argument(tmp_path: Path):
    shutil.copy(APP / "run.sh", tmp_path)
    done = _run(tmp_path, "--port", "1")
    assert done.returncode == 1 and "--port" in done.stderr
    assert not (tmp_path / "venv").exists()


def test_every_direct_requirement_is_pinned():
    pins = {
        name: set(re.findall(r"^([\w.-]+)(?:\[\w+\])?==(\S+)$", (APP / name).read_text(), re.M))
        for name in ("requirements.in", "requirements.txt")
    }
    assert pins["requirements.in"] and pins["requirements.in"] <= pins["requirements.txt"]
