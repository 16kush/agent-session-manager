"""Shared bounded log buffer, subprocess job runner (SIGTERM -> SIGKILL), and job registry."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import os
from pathlib import Path
import signal
import subprocess
import threading
import time
from typing import Any, Callable
import uuid


class LogBuffer:
    """Thread-safe bounded ring buffer of indexed log entries."""

    def __init__(self, maxlen: int = 2000) -> None:
        self._entries: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._seq = 0
        self._lock = threading.Lock()

    def append(self, text: str, level: str = "INFO") -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            entry = {"seq": self._seq, "level": level, "text": text, "ts": time.time()}
            self._entries.append(entry)
            return entry

    def since(self, seq: int = 0) -> tuple[int, list[dict[str, Any]]]:
        with self._lock:
            items = [e for e in self._entries if e["seq"] > seq]
            return self._seq, items

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._entries)


@dataclass
class ProcessJob:
    """Managed subprocess running in its own process group (`setsid`) with SIGTERM -> SIGKILL stop."""

    id: str
    argv: list[str]
    cwd: Path | None = None
    env: dict[str, str] | None = None
    classify: Callable[[str], str] = lambda _line: "INFO"
    on_update: Callable[[], None] | None = None
    logs: LogBuffer = field(default_factory=LogBuffer)
    status: str = "pending"
    returncode: int | None = None
    pid: int | None = None
    started_at: float | None = None
    ended_at: float | None = None
    _proc: subprocess.Popen[str] | None = field(default=None, repr=False)
    _done_event: threading.Event = field(default_factory=threading.Event, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def start(self) -> None:
        with self._lock:
            if self.status != "pending":
                return
            self.started_at = time.time()
            self.status = "running"
            self._proc = subprocess.Popen(
                self.argv,
                cwd=str(self.cwd) if self.cwd else None,
                env=self.env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
            self.pid = self._proc.pid
        t = threading.Thread(target=self._reader_loop, daemon=True)
        t.start()
        if self.on_update:
            self.on_update()

    def _reader_loop(self) -> None:
        proc = self._proc
        assert proc is not None
        try:
            if proc.stdout is not None:
                for raw in proc.stdout:
                    line = raw.rstrip("\r\n")
                    self.logs.append(line, level=self.classify(line))
                    if self.on_update:
                        self.on_update()
            rc = proc.wait()
        except Exception as exc:
            self.logs.append(f"Process reader error: {exc}", level="ERROR")
            rc = -1
        with self._lock:
            self.returncode = rc
            self.ended_at = time.time()
            if self.status == "running":
                self.status = "exited" if rc == 0 else "failed"
            self._done_event.set()
        if self.on_update:
            self.on_update()

    def stop(self, grace: float = 3.0, force: bool = False) -> None:
        """Stop the process group gracefully with SIGTERM, escalating to SIGKILL after `grace` seconds."""
        with self._lock:
            proc = self._proc
            if self.status in ("exited", "failed", "stopped"):
                return
            self.status = "stopped"
        if proc is not None and proc.poll() is None:
            sig = signal.SIGKILL if force else signal.SIGTERM
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
            if not force and not self._done_event.wait(timeout=grace):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self._done_event.wait(timeout=1.0)
        with self._lock:
            if self.ended_at is None:
                self.ended_at = time.time()
            self._done_event.set()
        if self.on_update:
            self.on_update()

    def wait(self, timeout: float | None = None) -> bool:
        return self._done_event.wait(timeout=timeout)

    def to_summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "id": self.id,
                "argv": list(self.argv),
                "pid": self.pid,
                "status": self.status,
                "returncode": self.returncode,
                "started_at": self.started_at,
                "ended_at": self.ended_at,
            }


class JobRegistry:
    """Thread-safe registry of `ProcessJob`s with bounded eviction and `shutdown_all()`."""

    def __init__(self, max_jobs: int = 40) -> None:
        self._max_jobs = max_jobs
        self._jobs: dict[str, ProcessJob] = {}
        self._lock = threading.Lock()
        self._seq = 0

    def _bump(self) -> None:
        with self._lock:
            self._seq += 1

    def fingerprint(self) -> str:
        with self._lock:
            active = sum(1 for j in self._jobs.values() if j.status == "running")
            return f"{self._seq}:{active}"

    def start(self, argv: list[str], cwd: Path | None = None, env: dict[str, str] | None = None, classify: Callable[[str], str] | None = None) -> ProcessJob:
        job = ProcessJob(
            id=uuid.uuid4().hex[:10],
            argv=list(argv),
            cwd=cwd,
            env=env,
            classify=classify or (lambda _l: "INFO"),
            on_update=self._bump,
        )
        with self._lock:
            self._jobs[job.id] = job
            if len(self._jobs) > self._max_jobs:
                done_ids = [
                    jid
                    for jid, j in sorted(self._jobs.items(), key=lambda kv: kv[1].started_at or 0.0)
                    if j.status != "running"
                ]
                for jid in done_ids[: len(self._jobs) - self._max_jobs]:
                    self._jobs.pop(jid, None)
        job.start()
        return job

    def get(self, job_id: str) -> ProcessJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            ordered = sorted(self._jobs.values(), key=lambda j: j.started_at or 0.0, reverse=True)
            return [j.to_summary() for j in ordered]

    def shutdown_all(self, grace: float = 2.0) -> None:
        with self._lock:
            running = [j for j in self._jobs.values() if j.status == "running"]
        for job in running:
            job.stop(grace=grace)
