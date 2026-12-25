"""Unit and API tests for modules/ports_monitor."""

from __future__ import annotations

import os
from unittest.mock import patch

from fastapi.testclient import TestClient

from core.app import create_app
from core.module_api import ModuleManifest
from modules.ports_monitor import module as ports_mod
from modules.ports_monitor import service as ports_svc

SAMPLE_SS = """\
tcp LISTEN 0 200 127.0.0.1:8069 0.0.0.0:* users:(("python3",pid=4200,fd=7))
tcp LISTEN 0 200 127.0.0.1:5432 0.0.0.0:* users:(("postgres",pid=900,fd=5))
udp UNCONN 0 0 0.0.0.0:5353 0.0.0.0:*
tcp LISTEN 0 128 [::1]:8765 0.0.0.0:* users:(("uvicorn",pid=9999,fd=9))
"""

SAMPLE_PS = f"""\
 4200 {os.geteuid()} python3 01:12:00 python3 /opt/odoo/odoo-bin -c odoo.conf
  900 0 postgres 05:00:00 /usr/lib/postgresql/16/bin/postgres
 9999 {os.geteuid()} uvicorn 00:05:00 python3 -m uvicorn core.app:app
"""


def test_parse_ss_and_categorize() -> None:
    rows = ports_svc.parse_ss_output(SAMPLE_SS)
    assert len(rows) == 4
    assert rows[0]["port"] == 8069
    assert rows[0]["pid"] == 4200
    assert rows[3]["bind"] == "[::1]"
    assert ports_svc.categorize_port(8069, "python3 odoo-bin") == "odoo"
    assert ports_svc.categorize_port(5432, "postgres") == "db"
    assert ports_svc.categorize_port(8765, "uvicorn core.app:app") == "console"


def test_list_ports_filtering_and_kill_guards(monkeypatch) -> None:
    def fake_run(args, timeout=3.0):
        if args[0] == "ss":
            return SAMPLE_SS
        if args[0] == "ps":
            return SAMPLE_PS
        return ""

    monkeypatch.setattr(ports_svc, "_run_cmd", fake_run)
    all_ports = ports_svc.list_ports()
    assert len(all_ports) == 4
    odoo_only = ports_svc.list_ports(category="odoo")
    assert [p["port"] for p in odoo_only] == [8069]
    assert odoo_only[0]["killable"] is True

    db_only = ports_svc.list_ports(category="db")
    assert [p["port"] for p in db_only] == [5432]
    assert db_only[0]["killable"] is False


def test_ports_api_endpoints_and_safety(monkeypatch) -> None:
    def fake_run(args, timeout=3.0):
        if args[0] == "ss":
            return SAMPLE_SS
        if args[0] == "ps":
            return SAMPLE_PS
        return ""

    monkeypatch.setattr(ports_svc, "_run_cmd", fake_run)
    manifest = ModuleManifest(
        id="ports_monitor",
        title="Ports",
        static_dir=ports_mod.MODULE.static_dir,
        nav_tabs=ports_mod.MODULE.nav_tabs,
        build_router=ports_mod.build_router,
        order=30,
    )
    app = create_app(modules=[manifest])
    client = TestClient(app)

    res = client.get("/api/ports?category=odoo")
    assert res.status_code == 200
    assert res.json()["total_count"] == 1

    # Refuse PID 1
    bad = client.post("/api/ports/kill", json={"pid": 1}, headers={"X-Requested-With": "agent-ctl"})
    assert bad.status_code == 400

    # Refuse self PID
    self_res = client.post(
        "/api/ports/kill",
        json={"pid": os.getpid()},
        headers={"X-Requested-With": "agent-ctl"},
    )
    assert self_res.status_code == 400

    # Refuse foreign UID
    other = client.post("/api/ports/kill", json={"pid": 900}, headers={"X-Requested-With": "agent-ctl"})
    assert other.status_code == 403

    # Owned PID calls os.kill
    with patch("modules.ports_monitor.service.os.kill") as mock_kill:
        ok = client.post(
            "/api/ports/kill",
            json={"pid": 4200, "force": False},
            headers={"X-Requested-With": "agent-ctl"},
        )
        assert ok.status_code == 200
        mock_kill.assert_called_once()


def test_kill_refuses_non_listening_pids_and_app_parents(monkeypatch) -> None:
    parent = os.getppid()
    ss = SAMPLE_SS + f'tcp LISTEN 0 128 127.0.0.1:8766 0.0.0.0:* users:(("python3",pid={parent},fd=3))\n'
    ps = SAMPLE_PS + f" {parent} {os.geteuid()} python3 00:01:00 python3 -m uvicorn --reload\n"

    def fake_run(args, timeout=3.0):
        return ss if args[0] == "ss" else ps if args[0] == "ps" else ""

    monkeypatch.setattr(ports_svc, "_run_cmd", fake_run)
    with patch("modules.ports_monitor.service.os.kill") as mock_kill:
        # A user-owned process that listens on nothing: e.g. the browser or an editor.
        try:
            ports_svc.kill_port_pid(4321)
        except ValueError as exc:
            assert "not listening" in str(exc)
        else:
            raise AssertionError("killing a non-listening PID must be refused")
        # The process that started this one (uvicorn reloader, tray, terminal).
        try:
            ports_svc.kill_port_pid(parent)
        except ValueError as exc:
            assert "runs this app" in str(exc)
        else:
            raise AssertionError("killing an ancestor of the app must be refused")
        mock_kill.assert_not_called()

    parent_row = next(p for p in ports_svc.list_ports() if p["pid"] == parent)
    assert parent_row["killable"] is False
    assert parent_row["protected_reason"] == "app parent"
