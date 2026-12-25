"""Listening port and process inspection service for Agent Session Manager."""

from __future__ import annotations

import hashlib
import os
import re
import signal
import subprocess
import time
from typing import Any

_USERS_RE = re.compile(r'users:\(\("([^"]+)",pid=(\d+)')
_FINGERPRINT_CACHE: dict[str, Any] = {"ts": 0.0, "val": ""}


def _run_cmd(args: list[str], timeout: float = 3.0) -> str:
    """Execute a read-only command safely without a shell."""
    try:
        res = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_ss_output(raw: str) -> list[dict[str, Any]]:
    """Parse `ss -tulpnH` output into normalized socket rows."""
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int, int | None]] = set()
    for line in raw.splitlines():
        parts = line.split(None, 5)
        if len(parts) < 5:
            continue
        proto = parts[0].lower()
        state = parts[1].upper()
        local = parts[4]
        rest = parts[5] if len(parts) > 5 else ""
        if ":" not in local:
            continue
        bind, port_str = local.rsplit(":", 1)
        if not port_str.isdigit():
            continue
        port = int(port_str)
        pid: int | None = None
        proc = ""
        m = _USERS_RE.search(rest)
        if m:
            proc = m.group(1)
            pid = int(m.group(2))
        key = (proto, bind, port, pid)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "proto": proto,
                "state": state,
                "bind": bind,
                "port": port,
                "pid": pid,
                "process": proc,
            }
        )
    return rows


def inspect_pids(pids: set[int]) -> dict[int, dict[str, Any]]:
    """Return process metadata keyed by PID using `ps`."""
    valid = sorted(p for p in pids if p > 0)
    if not valid:
        return {}
    out = _run_cmd(
        ["ps", "-o", "pid=,uid=,comm=,etime=,args=", "-p", ",".join(str(p) for p in valid)]
    )
    info: dict[int, dict[str, Any]] = {}
    for line in out.splitlines():
        parts = line.strip().split(None, 4)
        if len(parts) < 4 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        pid = int(parts[0])
        info[pid] = {
            "uid": int(parts[1]),
            "comm": parts[2],
            "etime": parts[3],
            "args": parts[4] if len(parts) > 4 else parts[2],
        }
    return info


def categorize_port(port: int, command: str, pid: int | None = None) -> str:
    """Classify a listening port into console/odoo/db/dev/system."""
    cmd_l = command.lower()
    if pid is not None and pid == os.getpid():
        return "console"
    if port in (8765, 8799) and ("uvicorn" in cmd_l or "core.app" in cmd_l):
        return "console"
    if port in (8069, 8072) or "odoo" in cmd_l:
        return "odoo"
    if port in (5432, 5433, 6379, 27017, 3306) or "postgres" in cmd_l or "redis" in cmd_l:
        return "db"
    if 3000 <= port <= 9999 or any(k in cmd_l for k in ("python", "node", "uvicorn", "vite", "next")):
        return "dev"
    return "system"


def list_ports(category: str = "all", query: str = "") -> list[dict[str, Any]]:
    """Return enriched listening ports filtered by category and search query."""
    raw = _run_cmd(["ss", "-tulpnH"])
    rows = parse_ss_output(raw)
    pids = {r["pid"] for r in rows if r["pid"] is not None}
    proc_map = inspect_pids(pids)
    my_uid = os.geteuid()
    my_pid = os.getpid()
    app_tree = app_process_tree()
    q = query.strip().lower()
    cat_filter = category.strip().lower() or "all"

    items: list[dict[str, Any]] = []
    for row in rows:
        pid = row["pid"]
        meta = proc_map.get(pid, {}) if pid is not None else {}
        proc_name = meta.get("comm") or row["process"] or "—"
        args = meta.get("args") or proc_name
        uid = meta.get("uid")
        cat = categorize_port(row["port"], args, pid=pid)
        if cat_filter != "all" and cat != cat_filter:
            continue
        haystack = f"{row['port']} {row['proto']} {row['bind']} {proc_name} {args} {pid or ''}".lower()
        if q and q not in haystack:
            continue
        killable = bool(pid is not None and pid > 1 and pid not in app_tree and uid == my_uid)
        items.append(
            {
                **row,
                "process": proc_name,
                "command": args,
                "etime": meta.get("etime", "—"),
                "uid": uid,
                "category": cat,
                "killable": killable,
                "protected_reason": (
                    "self"
                    if pid == my_pid
                    else "app parent"
                    if pid in app_tree
                    else "no pid"
                    if pid is None
                    else "other user"
                    if uid != my_uid
                    else ""
                ),
            }
        )

    items.sort(key=lambda r: (r["port"], r["proto"], r["bind"]))
    return items


def _parent_pid(pid: int) -> int:
    """Return the parent PID from /proc, or 0 when it cannot be read."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            stat = fh.read()
    except OSError:
        return 0
    # Field 4 is the PPID; the command name (field 2) may contain spaces, so split after ")".
    fields = stat.rsplit(")", 1)[-1].split()
    return int(fields[1]) if len(fields) > 1 and fields[1].isdigit() else 0


def app_process_tree() -> set[int]:
    """Return this process and its ancestors: the uvicorn reloader, the tray, the terminal."""
    pids: set[int] = set()
    pid = os.getpid()
    while pid > 1 and pid not in pids:
        pids.add(pid)
        pid = _parent_pid(pid)
    return pids


def kill_port_pid(pid: int, force: bool = False) -> dict[str, Any]:
    """Signal a user-owned process that is listening on a port, with safety checks.

    Only PIDs that own a listening socket right now can be signalled, so the endpoint
    cannot be used against arbitrary processes, and never this app or its ancestors.
    """
    if pid <= 1:
        raise ValueError("Refusing to signal system PID <= 1")
    if pid == os.getpid():
        raise ValueError("Refusing to terminate this console itself")
    if pid in app_process_tree():
        raise ValueError(f"Refusing to signal PID {pid}: it runs this app (reloader, tray or terminal)")
    listening = {row["pid"] for row in parse_ss_output(_run_cmd(["ss", "-tulpnH"])) if row["pid"] is not None}
    if pid not in listening:
        raise ValueError(f"PID {pid} is not listening on any port")

    meta = inspect_pids({pid}).get(pid)
    if meta is None:
        raise ProcessLookupError(f"Process {pid} not found")
    if meta["uid"] != os.geteuid():
        raise PermissionError(f"Process {pid} is not owned by current user")

    sig = signal.SIGKILL if force else signal.SIGTERM
    os.kill(pid, sig)
    return {"pid": pid, "signal": sig.name, "command": meta["args"]}


def ports_fingerprint() -> str:
    """Return a cached lightweight fingerprint of listening TCP sockets for SSE."""
    now = time.monotonic()
    if now - _FINGERPRINT_CACHE["ts"] < 2.0 and _FINGERPRINT_CACHE["val"]:
        return _FINGERPRINT_CACHE["val"]
    raw = _run_cmd(["ss", "-tlnH"])
    digest = hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]
    _FINGERPRINT_CACHE["ts"] = now
    _FINGERPRINT_CACHE["val"] = digest
    return digest
