"""In-memory ring-buffer telemetry bus for inbound/outbound Agent Session Manager traffic."""

from __future__ import annotations

from collections import deque
import threading
import time
from typing import Any


class TelemetryBus:
    """Thread-safe ring buffer tracking inbound requests and outbound SSE/job events."""

    def __init__(self, maxlen: int = 120) -> None:
        self._lock = threading.Lock()
        self._events: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._seq = 0
        self._started_at = time.time()
        self._in_count = 0
        self._out_count = 0
        self._error_count = 0
        self._bytes_in = 0
        self._bytes_out = 0
        self._latency_sum_ms = 0.0

    def record(
        self,
        direction: str,
        channel: str,
        summary: str,
        *,
        status: int = 200,
        duration_ms: float = 0.0,
        bytes_count: int = 0,
        detail: str = "",
    ) -> dict[str, Any]:
        """Record an inbound or outbound event and return the normalized record."""
        with self._lock:
            self._seq += 1
            if direction == "in":
                self._in_count += 1
                self._bytes_in += max(0, bytes_count)
                self._latency_sum_ms += max(0.0, duration_ms)
            else:
                self._out_count += 1
                self._bytes_out += max(0, bytes_count)
            if status >= 400:
                self._error_count += 1

            ev = {
                "seq": self._seq,
                "ts": time.time(),
                "direction": direction,
                "channel": channel,
                "summary": summary,
                "status": status,
                "duration_ms": round(duration_ms, 1),
                "bytes": bytes_count,
                "detail": detail,
            }
            self._events.append(ev)
            return ev

    def snapshot(self, limit: int = 80) -> dict[str, Any]:
        """Return recent events and aggregate counters."""
        with self._lock:
            items = list(self._events)[-limit:]
            avg_ms = round(self._latency_sum_ms / self._in_count, 1) if self._in_count else 0.0
            return {
                "seq": self._seq,
                "uptime_s": round(time.time() - self._started_at, 1),
                "stats": {
                    "in_count": self._in_count,
                    "out_count": self._out_count,
                    "error_count": self._error_count,
                    "bytes_in": self._bytes_in,
                    "bytes_out": self._bytes_out,
                    "avg_ms": avg_ms,
                },
                "events": list(reversed(items)),
            }

    def since(self, last_seq: int) -> tuple[int, list[dict[str, Any]]]:
        """Return events with `seq > last_seq` in chronological order."""
        with self._lock:
            if self._seq <= last_seq:
                return last_seq, []
            fresh = [e for e in self._events if e["seq"] > last_seq]
            return self._seq, fresh

    def clear(self) -> None:
        """Clear buffered event rows while preserving uptime."""
        with self._lock:
            self._events.clear()
