from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess

from modules.agent_session_manager.models import CompactResult, DeleteResult, ProviderName, SessionDetail, SessionSummary, UpdateSessionRequest
from modules.agent_session_manager.services.trash import delete_paths_permanently, move_paths_to_trash


def format_resume_cmd(cli: str, project_path: str, session_id: str, require_abs_path: bool = False) -> str:
    """Build a shell command to resume a CLI session in its project directory."""
    if project_path and (not require_abs_path or project_path.startswith("/")):
        return f'cd "{project_path}" && {cli} --resume {session_id}'
    return f"{cli} --resume {session_id}"


def file_mtime_iso(path: Path) -> str:
    """Return a file's mtime as an ISO-8601 UTC string."""
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()


def failed_delete_result(provider: ProviderName, session_id: str, permanent: bool, message: str) -> DeleteResult:
    return DeleteResult(
        id=session_id,
        provider=provider,
        deleted=False,
        mode="permanent" if permanent else "trash",
        message=message,
    )


def apply_file_deletion(
    provider: ProviderName,
    session_id: str,
    paths: list[Path],
    permanent: bool,
    trash_dir: Path,
    permanent_msg: str,
) -> DeleteResult:
    """Move session paths to trash or permanently delete them, returning a DeleteResult."""
    if permanent:
        freed = delete_paths_permanently(paths)
        return DeleteResult(
            id=session_id,
            provider=provider,
            deleted=True,
            mode="permanent",
            freed_bytes=freed,
            message=permanent_msg,
        )
    freed, trash_dest = move_paths_to_trash(provider, session_id, paths, trash_root=trash_dir)
    return DeleteResult(
        id=session_id,
        provider=provider,
        deleted=True,
        mode="trash",
        freed_bytes=freed,
        message=f"Moved to trash: {trash_dest}",
    )


COMPACT_TIMEOUT_S = 600


def resolve_cli(name: str) -> str | None:
    """Path of a CLI on PATH, or in ~/.local/bin where the installers put it."""
    found = shutil.which(name)
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / name
    return str(fallback) if fallback.is_file() else None


def run_cli_compact(argv: list[str], cwd: Path | None = None) -> tuple[bool, str]:
    """Run a CLI's own compaction command; return `(exit code was 0, last output line)`."""
    try:
        proc = subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=COMPACT_TIMEOUT_S, stdin=subprocess.DEVNULL
        )
    except subprocess.TimeoutExpired:
        return False, f"{Path(argv[0]).name} did not finish within {COMPACT_TIMEOUT_S}s."
    except OSError as exc:
        return False, f"Could not run {Path(argv[0]).name}: {exc.strerror or exc}"
    lines = [ln.strip() for ln in f"{proc.stdout}\n{proc.stderr}".splitlines() if ln.strip()]
    return proc.returncode == 0, (lines[-1][:300] if lines else "")


class ProviderAdapter(ABC):
    """Common interface for Claude Code, Gemini CLI, and Antigravity (agy)."""

    name: ProviderName

    @abstractmethod
    def list_sessions(self, include_archived: bool = False, include_temp: bool = False) -> list[SessionSummary]:
        raise NotImplementedError

    @abstractmethod
    def get_session(self, session_id: str) -> SessionDetail | None:
        raise NotImplementedError

    def get_summary(self, session_id: str) -> SessionSummary | None:
        """Return lightweight session metadata without parsing the full transcript."""
        return next(
            (s for s in self.list_sessions(include_archived=True, include_temp=True) if s.id == session_id),
            None,
        )

    @abstractmethod
    def delete_session(self, session_id: str, permanent: bool = False) -> DeleteResult:
        raise NotImplementedError

    def update_session(self, session_id: str, req: UpdateSessionRequest) -> SessionSummary | None:
        raise NotImplementedError(f"{self.name} does not support updating session metadata")

    def matches_text(self, session_id: str, query: str) -> bool:
        """Check if a session's transcript contains `query` (case-insensitive)."""
        return False

    def compact_session(self, session_id: str) -> CompactResult:
        """Compact through the CLI's own command; providers whose CLI has none keep this answer."""
        return CompactResult(
            id=session_id,
            provider=self.name,
            compacted=False,
            message=f"The {self.name} CLI has no compaction command for a saved session.",
        )

    def forget_session(self, session_id: str) -> None:
        """Called after a trashed session is purged for good; drop any index kept outside its files."""
        return None


def file_contains_text(path: Path, query: str) -> bool:
    """Stream-search a text/JSONL file for `query` (case-insensitive) without loading it all."""
    needle = query.lower()
    if not path.is_file():
        return False
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if needle in line.lower():
                    return True
    except OSError:
        return False
    return False
