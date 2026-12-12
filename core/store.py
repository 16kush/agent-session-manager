"""Thread-safe, atomic JSON file store that refuses to silently overwrite corrupt data."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any, Callable, TypeVar

T = TypeVar("T")


class StoreCorruptError(RuntimeError):
    """Raised when an existing JSON store cannot be parsed or has an unexpected root type."""


class JsonStore:
    """Atomic JSON store with fsync, lock-protected mutations, and corrupt-file protection."""

    def __init__(self, path: Path, default: Any) -> None:
        self.path = path
        self._default = default
        self._lock = threading.RLock()

    def read(self) -> Any:
        """Read and return the JSON payload, or a deep copy of `default` if the file is missing."""
        with self._lock:
            if not self.path.is_file():
                return copy.deepcopy(self._default)
            try:
                raw = self.path.read_text(encoding="utf-8")
                data = json.loads(raw)
            except (OSError, json.JSONDecodeError) as exc:
                raise StoreCorruptError(f"Corrupt JSON store {self.path}: {exc}") from exc
            if self._default is not None and not isinstance(data, type(self._default)):
                raise StoreCorruptError(
                    f"Unexpected JSON root type in {self.path}: expected {type(self._default).__name__}, got {type(data).__name__}"
                )
            return data

    def write(self, data: Any) -> None:
        """Atomically write `data` to `self.path` with flush + fsync."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=self.path.parent, prefix=f".{self.path.name}.", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(data, indent=2))
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, self.path)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise

    def mutate(self, fn: Callable[[Any], T]) -> tuple[Any, T]:
        """Read, apply `fn(data)` under lock, write back atomically, and return `(updated, result)`."""
        with self._lock:
            data = self.read()
            result = fn(data)
            self.write(data)
            return data, result
