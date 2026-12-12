"""Fast stat-only fingerprinting and TTL caching helpers."""

from __future__ import annotations

from functools import wraps
import os
from pathlib import Path
import threading
import time
from typing import Callable, Iterable, TypeVar

F = TypeVar("F", bound=Callable[..., object])


def stat_fingerprint(paths: Iterable[Path], recursive: bool = False) -> str:
    """Compute a fast stat-only fingerprint (`count:max_ns:total_ns`) for `paths`."""
    count = 0
    max_ns = 0
    total_ns = 0

    def _record(target: Path) -> None:
        nonlocal count, max_ns, total_ns
        try:
            st = target.stat()
        except OSError:
            return
        count += 1
        ns = st.st_mtime_ns
        total_ns += ns
        if ns > max_ns:
            max_ns = ns

    def _walk(directory: Path) -> None:
        try:
            with os.scandir(directory) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    nonlocal count, max_ns, total_ns
                    count += 1
                    ns = st.st_mtime_ns
                    total_ns += ns
                    if ns > max_ns:
                        max_ns = ns
                    if entry.is_dir(follow_symlinks=False):
                        _walk(Path(entry.path))
        except OSError:
            return

    for p in paths:
        _record(p)
        if recursive and p.is_dir():
            _walk(p)

    return f"{count}:{max_ns}:{total_ns}"


def ttl_cache(seconds: float) -> Callable[[F], F]:
    """Thread-safe TTL cache decorator for zero-arg or hashable-arg functions."""

    def _decorator(fn: F) -> F:
        lock = threading.Lock()
        cache: dict[tuple[Any, ...], tuple[float, object]] = {}

        @wraps(fn)
        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            key = (args, tuple(sorted(kwargs.items())))
            now = time.monotonic()
            with lock:
                hit = cache.get(key)
                if hit is not None and (now - hit[0]) < seconds:
                    return hit[1]
            val = fn(*args, **kwargs)
            with lock:
                cache[key] = (time.monotonic(), val)
            return val

        def _clear() -> None:
            with lock:
                cache.clear()

        _wrapped.clear = _clear  # type: ignore[attr-defined]
        return _wrapped  # type: ignore[return-value]

    return _decorator
