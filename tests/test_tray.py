"""Unit tests for pure-Python helpers in tray.py."""

from pathlib import Path
import socket

import tray


def test_get_server_config_defaults_and_validation(monkeypatch):
    monkeypatch.delenv("HOST", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    assert tray.get_server_config() == ("127.0.0.1", 8765)

    monkeypatch.setenv("HOST", "127.0.0.2")
    monkeypatch.setenv("PORT", "9000")
    assert tray.get_server_config() == ("127.0.0.2", 9000)

    monkeypatch.setenv("PORT", "99999")
    assert tray.get_server_config() == ("127.0.0.2", 8765)

    monkeypatch.setenv("PORT", "not-a-port")
    assert tray.get_server_config() == ("127.0.0.2", 8765)


def test_build_dashboard_url():
    assert tray.build_dashboard_url("127.0.0.1", 8765) == "http://127.0.0.1:8765"
    assert tray.build_dashboard_url("0.0.0.0", 9001) == "http://127.0.0.1:9001"


def test_build_uvicorn_cmd(tmp_path: Path):
    # Not installed yet: run.sh does that first.
    assert tray.build_uvicorn_cmd(tmp_path, "127.0.0.1", 8765) == [str(tmp_path / "run.sh")]

    python_bin = tmp_path / "venv" / "bin" / "python"
    python_bin.parent.mkdir(parents=True)
    python_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    cmd = tray.build_uvicorn_cmd(tmp_path, "127.0.0.1", 8765)
    assert cmd[:3] == [str(python_bin), "-m", "uvicorn"]
    assert "core.app:app" in cmd
    assert "--app-dir" in cmd and str(tmp_path) in cmd
    assert "--no-access-log" not in cmd
    assert "--log-level" in cmd and cmd[cmd.index("--log-level") + 1] == "info"


def test_is_port_open():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        assert tray.is_port_open("127.0.0.1", port) is True
    assert tray.is_port_open("127.0.0.1", port) is False
