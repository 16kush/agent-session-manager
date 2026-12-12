from __future__ import annotations

from pathlib import Path
from typing import Any


DEFAULT_SKILL_DIRS: dict[str, list[Path]] = {
    "claude": [Path.home() / ".claude" / "skills"],
    "gemini": [Path.home() / ".gemini" / "skills"],
    "agy": [
        Path.home() / ".gemini" / "antigravity-cli" / "builtin" / "skills",
        Path.home() / ".gemini" / "antigravity-cli" / "skills",
        Path.home() / ".gemini" / "skills",
    ],
}


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Extract simple YAML frontmatter key/value pairs and markdown body."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta: dict[str, str] = {}
    current_key = ""
    for line in parts[1].splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            current_key = k.strip()
            val = v.strip().lstrip(">-").strip()
            meta[current_key] = val
        elif current_key and line.startswith("  "):
            meta[current_key] = (meta[current_key] + " " + line.strip()).strip()
    return meta, parts[2].lstrip("\n")


def list_skills(
    skill_dirs: dict[str, list[Path]] | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    """Discover SKILL.md files across Claude, Gemini, and agy."""
    dirs = skill_dirs or DEFAULT_SKILL_DIRS
    by_name: dict[str, dict[str, Any]] = {}

    for provider, roots in dirs.items():
        for root in roots:
            if not root.is_dir():
                continue
            for entry in sorted(root.iterdir()):
                if not entry.is_dir() or entry.name.startswith("."):
                    continue
                skill_md = entry / "SKILL.md"
                if not skill_md.is_file():
                    continue
                try:
                    raw = skill_md.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                meta, body = _parse_frontmatter(raw)
                name = meta.get("name") or entry.name
                rec = by_name.setdefault(
                    name,
                    {
                        "name": name,
                        "description": meta.get("description", ""),
                        "providers": [],
                        "paths": {},
                        "body": body,
                    },
                )
                if provider not in rec["providers"]:
                    rec["providers"].append(provider)
                rec["paths"][provider] = str(skill_md)
                if not rec["description"] and meta.get("description"):
                    rec["description"] = meta["description"]

    items = sorted(by_name.values(), key=lambda s: s["name"].lower())
    if query:
        needle = query.lower()
        items = [
            s
            for s in items
            if needle in s["name"].lower()
            or needle in s["description"].lower()
            or needle in s["body"].lower()
        ]
    return items
