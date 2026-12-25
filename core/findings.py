"""What this computer has of the things modules work with, and what to say when something is missing."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil

from core.workspace import discover_repos


@dataclass(frozen=True)
class Finding:
    folder: Path  # the code folder
    assistants: tuple[str, ...] = ()
    repos: int = 0


def look_around(folder: Path, home: Path | None = None) -> Finding:
    home = home or Path.home()
    kinds = (("Claude", "claude", ".claude"), ("Gemini", "gemini", ".gemini"), ("Antigravity", "agy", ".gemini/antigravity-cli"))
    return Finding(
        folder=folder,
        assistants=tuple(name for name, cli, data in kinds if (home / data).is_dir() or shutil.which(cli)),
        repos=len(discover_repos(folder)),
    )


def needs_assistant(found: Finding) -> str:
    return "" if found.assistants else "No Claude, Gemini or Antigravity found. Their chats show up here once you have used one of them."


def needs_repos(found: Finding) -> str:
    return "" if found.repos else "No git repositories in your code folder. Clone one there, or choose another folder in Settings."
